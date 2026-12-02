import json
import re
import threading
import unicodedata
import asyncio
import edge_tts
from flask import Response
from flask import Flask, request, jsonify, render_template
import paho.mqtt.client as mqtt

from llm import parse_llm


# =========================
# Configuration
# =========================

app = Flask(__name__)

ROOM = "chambre"
PREFIX = "chimou-home"            # identique à PFX dans le sketch ESP8266
BROKER = "broker.hivemq.com"
SEUIL_SOMBRE = 100                # le capteur envoie 0 (sombre) ou 1000 (clair)

DEVICES = ["chambre/light", "chambre/fan"]

TEXTS = {
    "fr": {
        "chambre/light": ("Lumière éteinte", "Lumière allumée"),
        "chambre/fan": ("Ventilateur éteint", "Ventilateur allumé"),
        "no_reply": "L’ESP8266 n’a pas répondu. Vérifiez qu’il est allumé et connecté.",
        "unknown": "Appareil inconnu.",
    },
    "en": {
        "chambre/light": ("Light off", "Light on"),
        "chambre/fan": ("Fan off", "Fan on"),
        "no_reply": "The ESP8266 did not respond. Check that it is powered and connected.",
        "unknown": "Unknown device.",
    },
    "ar": {
        "chambre/light": ("تم إطفاء الضوء", "تم تشغيل الضوء"),
        "chambre/fan": ("تم إطفاء المروحة", "تم تشغيل المروحة"),
        "no_reply": "لم يستجب الـ ESP8266. تأكد من أنه يعمل ومتصل بالشبكة.",
        "unknown": "جهاز غير معروف.",
    },
}

def detect_lang(text):
    if re.search(r"[\u0600-\u06FF]", text):
        return "ar"
    if re.search(r"\b(hi|hello|hey|the|please|turn|light|fan|what|how|is|on|off)\b", text.lower()):
        return "en"
    return "fr"

state = {key: False for key in DEVICES}
state.update({"temp": None, "hum": None, "motion": False, "lux": None})


# =========================
# MQTT
# =========================

confirmations = {}


def on_connect(client, userdata, flags, reason_code, properties):
    client.subscribe(f"{PREFIX}/#")
    print("MQTT : abonné à", f"{PREFIX}/#")


def on_message(client, userdata, msg):
    topic = msg.topic.removeprefix(PREFIX + "/")
    text = msg.payload.decode(errors="ignore")
    try:
        if topic == "sensors/dht":
            d = json.loads(text)
            state["temp"], state["hum"] = d["temp"], d["hum"]
        elif topic == "sensors/motion":
            state["motion"] = (text == "ON")
        elif topic == "sensors/light":
            state["lux"] = json.loads(text)["lux"]
        else:
            m = re.fullmatch(r"(\w+)/(\w+)/state", topic)
            if m and f"{m[1]}/{m[2]}" in DEVICES:
                key = f"{m[1]}/{m[2]}"
                state[key] = (text == "ON")
                if key in confirmations:
                    confirmations[key].set()
    except Exception as e:
        print("Erreur message :", topic, e)


client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.on_connect = on_connect
client.on_message = on_message

try:
    client.connect(BROKER, 1883)
    client.loop_start()
    MQTT_OK = True
    print("MQTT connecté à", BROKER)
except Exception as e:
    MQTT_OK = False
    print("Mode démo : MQTT indisponible", e)


# =========================
# Parser de secours (sans LLM)
# =========================

KINDS = {"light": ["lumiere", "lampe", "eclairage"],
         "fan": ["ventilateur", "ventilo"]}
ON_WORDS = ["allume", "active", "mets", "demarre"]
OFF_WORDS = ["eteins", "eteint", "coupe", "arrete", "stoppe"]


def normalize(text):
    text = unicodedata.normalize("NFD", text.lower())
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return text.replace("’", " ").replace("'", " ")


def find(text, table):
    for key, words in table.items():
        if any(w in text for w in words):
            return key
    return None


def parse(message):
    t = normalize(message)
    action = ("ON" if any(w in t for w in ON_WORDS)
              else "OFF" if any(w in t for w in OFF_WORDS) else None)
    kind = find(t, KINDS)

    if action and re.search(r"\bpas\b|\bjamais\b", t):
        return {"intent": "NEGATION"}
    if action == "OFF" and re.search(r"\btout\b", t):
        return {"intent": "ALL_OFF"}
    if action and kind:
        return {"intent": "CONTROL", "key": f"{ROOM}/{kind}", "on": action == "ON"}
    if action:
        return {"intent": "ASK_DEVICE"}

    if kind:
        return {"intent": "GET_DEVICE", "key": f"{ROOM}/{kind}"}
    if re.search(r"temperature|degre|chaud|froid|humidite", t):
        return {"intent": "GET_TEMP"}
    if re.search(r"sombre|luminosite|\bclair\b|obscur", t):
        return {"intent": "GET_LIGHT"}
    if re.search(r"quelqu un|mouvement|presence|personne", t):
        return {"intent": "GET_MOTION"}
    if re.search(r"\betat\b|rapport|status|resume", t):
        return {"intent": "GET_STATUS"}
    if re.search(r"bonjour|salut|coucou", t):
        return {"intent": "HELLO"}
    return {"intent": "UNKNOWN"}


# =========================
# Commander les appareils
# =========================
def send_command(key, turn_on):
    if not MQTT_OK:                       # mode démo
        state[key] = turn_on
        return None
    event = threading.Event()
    confirmations[key] = event
    client.publish(f"{PREFIX}/{key}/set", "ON" if turn_on else "OFF", qos=1)
    return event


def result_text(key, event, lang):
    T = TEXTS[lang]
    if event is not None and not event.wait(timeout=3):
        return T["no_reply"]
    off_text, on_text = T[key]
    return on_text if state[key] else off_text


def set_device(key, turn_on, lang):
    return result_text(key, send_command(key, turn_on), lang)


def set_all_off(lang):
    events = {k: send_command(k, False) for k in DEVICES}   # toutes les commandes d'abord
    return "\n".join(result_text(k, ev, lang) for k, ev in events.items())


# =========================
# Répondre à une intention
# =========================

def answer(r, lang="fr"):
    T = TEXTS[lang]
    intent = r.get("intent")

    if intent == "CONTROL":
        key = r.get("key")
        if key not in DEVICES:                      # liste blanche
            return T["unknown"]
        return set_device(key, bool(r.get("on")), lang)

    if intent == "ALL_OFF":
        return set_all_off(lang)

    if intent == "GET_DEVICE":
        key = r.get("key")
        if key not in DEVICES:
            return T["unknown"]
        off_text, on_text = T[key]
        return on_text if state[key] else off_text

    if intent == "GET_TEMP":
        if state["temp"] is None:
            return "Je n'ai pas encore de mesure de température."
        return f"Il fait {state['temp']:.1f} °C, humidité {round(state['hum'])} %."

    if intent == "GET_LIGHT":
        if state["lux"] is None:
            return "Je n'ai pas encore de mesure de luminosité."
        return "Il fait sombre." if state["lux"] < SEUIL_SOMBRE else "Il fait clair."

    if intent == "GET_MOTION":
        return "Un mouvement est détecté." if state["motion"] else "Aucun mouvement détecté."

    if intent == "GET_STATUS":
        lines = ["• " + T[k][1 if state[k] else 0] for k in DEVICES]
        if state["temp"] is not None:
            lines.append(f"• Température : {state['temp']:.1f} °C")
        lines.append("• Mouvement détecté" if state["motion"] else "• Aucun mouvement")
        return "\n".join(lines)

    if intent == "CHAT":
        return r.get("text", "")

    if intent == "ASK_DEVICE":
        return "Quel appareil ? (lumière ou ventilateur)"

    if intent == "NEGATION":
        return "D’accord, je ne change rien."

    if intent == "HELLO":
        return "Bonjour ! Dites-moi quoi allumer, éteindre ou mesurer."

    return "Je n’ai pas compris. Essayez : « allume la lumière » ou « quelle est la température ? »."


def build_etat():
    T = TEXTS["fr"]          # l'état est décrit au LLM en français, il répond dans la langue de l'utilisateur
    parts = [T[k][1 if state[k] else 0] for k in DEVICES]
    if state["temp"] is not None:
        parts.append(f"température {state['temp']:.1f} °C, humidité {round(state['hum'])} %")
    else:
        parts.append("température et humidité : aucune mesure reçue, le capteur ne répond pas")
    if state["lux"] is not None:
        parts.append("il fait sombre" if state["lux"] < SEUIL_SOMBRE else "il fait clair")
    else:
        parts.append("luminosité : aucune mesure reçue")
    parts.append("mouvement détecté" if state["motion"] else "aucun mouvement")
    return ", ".join(parts)


def handle(message, history=None):
    lang = detect_lang(message)
    result = parse_llm(message, history, build_etat())
    if result is None:
        result = [parse(message)]
    replies = [answer(r, lang) for r in result[:3]]
    return "\n".join(dict.fromkeys(replies))


@app.route("/")
def index():
    return render_template("index.html")
VOICES = {
    "ar": "ar-TN-HediNeural",       # ou "ar-TN-ReemNeural" (voix féminine)
    "fr": "fr-FR-DeniseNeural",
    "en": "en-US-JennyNeural",
}

async def synth(text, voice):
    audio = b""
    async for chunk in edge_tts.Communicate(text, voice).stream():
        if chunk["type"] == "audio":
            audio += chunk["data"]
    return audio


@app.route("/tts", methods=["POST"])
def tts():
    text = (request.get_json() or {}).get("text", "")[:500].strip()
    if not text:
        return "", 400
    voice = VOICES[detect_lang(text)]
    try:
        audio = asyncio.run(synth(text, voice))
    except Exception as e:
        print("Erreur TTS :", e)
        return "", 502
    return Response(audio, mimetype="audio/mpeg")

@app.route("/chat", methods=["POST"])
def chat():
    data = request.get_json() or {}
    message = data.get("message", "")[:300]
    history = data.get("history", [])
    return jsonify({"reponse": handle(message, history)})


if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)