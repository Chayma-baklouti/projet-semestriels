import json
import threading
import unicodedata
import re
from flask import Flask, request, jsonify, render_template
import paho.mqtt.client as mqtt

app = Flask(__name__)

# ---------- 1. Les appareils ----------
# clé = "pièce/type"  ->  (texte si éteint, texte si allumé)
DEVICES = {
    "salon/light":   ("Lumière du salon éteinte",     "Lumière du salon allumée"),
    "chambre/light": ("Lumière de la chambre éteinte", "Lumière de la chambre allumée"),
    "cuisine/light": ("Lumière de la cuisine éteinte", "Lumière de la cuisine allumée"),
    "cuisine/fan":   ("Ventilateur éteint",            "Ventilateur allumé"),
    "entree/door":   ("La porte est fermée",           "La porte est ouverte"),
}
state = {k: False for k in DEVICES}
state["temp"] = 24.0
state["hum"] = 48.0

# ---------- 2. Connexion MQTT (avec repli en mode démo) ----------
confirmations = {}   # pour attendre la réponse de l'ESP32

def on_message(client, userdata, msg):
    topic, text = msg.topic, msg.payload.decode()
    if topic == "home/sensors/dht":                      # {"temp":24.5,"hum":48}
        try:
            d = json.loads(text)
            state["temp"], state["hum"] = d["temp"], d["hum"]
        except Exception:
            pass
        return
    m = re.match(r"home/(\w+)/(\w+)/state$", topic)
    if m and f"{m[1]}/{m[2]}" in DEVICES:
        key = f"{m[1]}/{m[2]}"
        state[key] = text in ("ON", "OPEN")
        if key in confirmations:
            confirmations[key].set()                     # "l'ESP32 a répondu"

client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
client.on_message = on_message
try:
    client.connect("localhost", 1883)
    client.subscribe("home/#")
    client.loop_start()
    MQTT_OK = True
    print("MQTT connecté")
except Exception:
    MQTT_OK = False
    print("Pas de broker MQTT : mode démo")

# ---------- 3. Comprendre les phrases ----------
ROOMS = {"salon": ["salon", "sejour"], "chambre": ["chambre"], "cuisine": ["cuisine"]}
KINDS = {"light": ["lumiere", "lampe", "eclairage"], "fan": ["ventilateur", "ventilo"], "door": ["porte"]}
ON_WORDS = ["allume", "active", "mets", "ouvre", "demarre"]
OFF_WORDS = ["eteins", "eteint", "coupe", "arrete", "ferme", "stoppe"]
last_room = None   # petite mémoire de la dernière pièce citée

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
    global last_room
    t = normalize(message)
    action = "ON" if any(w in t for w in ON_WORDS) else \
             "OFF" if any(w in t for w in OFF_WORDS) else None

    if action == "OFF" and re.search(r"\btout\b", t):
        return {"intent": "ALL_OFF"}
    if re.search(r"temperature|degre|chaud|froid", t):
        return {"intent": "GET_TEMP"}
    if re.search(r"\betat\b|rapport|status|resume", t):
        return {"intent": "GET_STATUS"}

    if action:
        kind, room = find(t, KINDS), find(t, ROOMS)
        if not kind and room:
            kind = "light"                  # "allume le salon" = la lumière
        if not kind:
            return {"intent": "UNKNOWN"}
        if kind == "fan":
            room = "cuisine"
        if kind == "door":
            room = "entree"
        if not room:
            room = last_room
        if not room:
            return {"intent": "ASK_ROOM"}
        last_room = room
        return {"intent": "CONTROL", "key": f"{room}/{kind}", "on": action == "ON"}

    if re.search(r"bonjour|salut|coucou", t):
        return {"intent": "HELLO"}
    return {"intent": "UNKNOWN"}

# ---------- 4. Commander un appareil ----------
def set_device(key, on):
    off_text, on_text = DEVICES[key]
    if not MQTT_OK:                                       # mode démo
        state[key] = on
        return on_text if on else off_text

    payload = ("OPEN" if on else "CLOSE") if key.endswith("door") else ("ON" if on else "OFF")
    confirmations[key] = threading.Event()
    client.publish(f"home/{key}/set", payload, qos=1)
    if confirmations[key].wait(timeout=3):                # attend la réponse de l'ESP32
        return on_text if state[key] else off_text
    return "L’ESP32 n’a pas répondu. Vérifiez qu’il est allumé et connecté."

# ---------- 5. Répondre au message ----------
def handle(message):
    r = parse(message)
    intent = r["intent"]

    if intent == "CONTROL":
        return set_device(r["key"], r["on"])
    if intent == "ALL_OFF":
        results = [set_device(k, False) for k in DEVICES if not k.endswith("door")]
        return "\n".join(results)
    if intent == "GET_TEMP":
        return f"Il fait {state['temp']:.1f} °C, humidité {round(state['hum'])} %."
    if intent == "GET_STATUS":
        lines = [("• " + DEVICES[k][1 if state[k] else 0]) for k in DEVICES]
        lines.append(f"• Température : {state['temp']:.1f} °C")
        return "\n".join(lines)
    if intent == "ASK_ROOM":
        return "Dans quelle pièce ? (salon, chambre ou cuisine)"
    if intent == "HELLO":
        return "Bonjour ! Dites-moi quoi allumer, éteindre ou mesurer."
    return "Je n’ai pas compris. Essayez : « allume le salon » ou « quelle est la température ? »."

# ---------- 6. Les routes Flask ----------
@app.route("/")
def index():
    return render_template("index.html")

@app.route("/chat", methods=["POST"])
def chat():
    message = (request.get_json() or {}).get("message", "")
    return jsonify({"reponse": handle(message)})

if __name__ == "__main__":
    app.run(debug=False, port=5000)     # debug=False : évite de lancer MQTT deux fois