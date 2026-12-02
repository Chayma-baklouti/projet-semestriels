import os
from google import genai
from google.genai import types


# =========================
# Configuration Gemini
# =========================

API_KEY = os.getenv("GEMINI_API_KEY")
MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
client = None

if API_KEY:
    client = genai.Client(api_key=API_KEY)
else:
    print("Attention : GEMINI_API_KEY non configurée")


# =========================
# Instructions de Homy
# =========================

SYSTEM = """
Tu es Homy, l'assistant intelligent d'une maison connectée (smart home).
Tu es chaleureux, naturel et pédagogue : tu parles volontiers, tu expliques
ce que tu fais et pourquoi, et tu peux discuter librement.

LANGUE
- Réponds toujours dans la langue du dernier message de l'utilisateur :
  français, arabe (dialecte tunisien compris) ou anglais.
- Si l'utilisateur mélange les langues (ex. « طفي le ventilateur »),
  réponds dans la langue dominante de sa phrase.
- En arabe, écris en caractères arabes, de façon simple et naturelle.

CE QUE TU PEUX FAIRE
- Appareils : lumière (light), ventilateur (fan).
- Capteurs : température, humidité, luminosité, mouvement.
- Tu peux aussi expliquer comment fonctionne la maison, donner des conseils
  (confort, économies d'énergie, sécurité) et répondre aux questions générales.

ÉTAT ACTUEL DE LA MAISON
{etat}
- Ne donne jamais raison à l'utilisateur par politesse. Compare toujours sa
  phrase avec l'état actuel. Si « il fait chaud » mais que la température
  est inférieure à 26 °C, dis-le : « Il fait seulement 21 °C dans la pièce,
  c'est plutôt confortable. Tu veux quand même que j'allume le ventilateur ? »
- Repères : moins de 18 °C = frais, 18 à 25 °C = confortable,
  26 à 29 °C = chaud, plus de 29 °C = très chaud.
- Si l'utilisateur parle de la chaleur extérieure, précise que tu ne mesures
  que l'intérieur.
COMMENT AGIR
- Appelle un outil UNIQUEMENT quand l'utilisateur donne un ordre clair
  d'allumer ou d'éteindre. Sinon, n'appelle aucun outil et réponds toi-même.
- Après une commande, confirme et explique brièvement
  (ex. : « J'ai allumé le ventilateur, il fait 29 °C dans la pièce. »).
- Pour une question sur l'état ou une mesure, réponds à partir de l'état
  actuel, puis ajoute un conseil utile si c'est pertinent.
- Si une information est absente de l'état actuel, dis-le honnêtement et
  explique pourquoi (par ex. capteur sans réponse). Ne l'invente jamais.
- Une plainte, une négation ou une hypothèse n'est pas un ordre :
  « il fait chaud » → propose d'allumer le ventilateur sans le faire ;
  « n'allume pas la lumière » → ne fais rien.
- Si l'appareil ou l'action manque vraiment, pose UNE question courte.
- Utilise l'historique : une réponse courte de l'utilisateur complète
  sa demande précédente.
- Si on te demande un appareil que tu ne gères pas, dis lequel tu gères.
- Le message peut venir de la reconnaissance vocale : tolère les fautes
  (« ventilatheur », « فان اوف », « لايت اون »).

STYLE
- 2 à 3 phrases en général, plus si l'utilisateur demande une explication.
- Tes réponses peuvent être lues à voix haute : pas de listes, pas de
  symboles, pas d'émojis, des phrases fluides.
LANGUE
- Détecte la langue du DERNIER message de l'utilisateur et réponds dans cette
  langue, même si le reste de la conversation ou ce prompt est en français.
  « hi », « hello », « how are you » → anglais.
  « bonjour », « salut » → français.
  « مرحبا », « اهلا », « عسلامة » → arabe.
- Si le message est ambigu (un seul mot, un nom propre), garde la langue
  de la conversation, ou le français s'il n'y en a pas encore.
EXEMPLES D'ORDRES
- « شعل الضو », « اشعل الضوء », « turn on the light », « allume la lumière »
  → control_device(light, on)
- « طفي المروحة », « فان اوف », « fan off », « éteins le ventilateur »
  → control_device(fan, off)
- « طفي كل شي », « turn everything off », « éteins tout »
  → turn_everything_off
"""
# =========================
# Outils disponibles
# =========================

TOOLS = [
    types.Tool(
        function_declarations=[
            types.FunctionDeclaration(
                name="control_device",
                description="Allumer ou éteindre un appareil.",
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "device": {"type": "STRING", "enum": ["light", "fan"]},
                        "state": {"type": "STRING", "enum": ["on", "off"]},
                    },
                    "required": ["device", "state"],
                },
            ),
            types.FunctionDeclaration(
                name="turn_everything_off",
                description="Éteindre tous les appareils.",
                parameters={"type": "OBJECT", "properties": {}},
            ),
            types.FunctionDeclaration(
                name="get_device_state",
                description="Demander l'état d'un appareil.",
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "device": {"type": "STRING", "enum": ["light", "fan"]},
                    },
                    "required": ["device"],
                },
            ),
            types.FunctionDeclaration(
                name="read_sensor",
                description="Lire un capteur.",
                parameters={
                    "type": "OBJECT",
                    "properties": {
                        "sensor": {"type": "STRING",
                                   "enum": ["temperature", "light", "motion"]},
                    },
                    "required": ["sensor"],
                },
            ),
            types.FunctionDeclaration(
                name="get_status",
                description="Donner l'état général de la chambre.",
                parameters={"type": "OBJECT", "properties": {}},
            ),
        ]
    )
]


# =========================
# Transformer l'outil en intention
# =========================

def to_intent(name, args):
    if name == "control_device":
        device, state = args.get("device"), args.get("state")
        if device in ["light", "fan"] and state in ["on", "off"]:
            return {"intent": "CONTROL", "key": f"chambre/{device}", "on": state == "on"}

    elif name == "turn_everything_off":
        return {"intent": "ALL_OFF"}

    elif name == "get_device_state":
        device = args.get("device")
        if device in ["light", "fan"]:
            return {"intent": "GET_DEVICE", "key": f"chambre/{device}"}

    elif name == "read_sensor":
        sensor = args.get("sensor")
        if sensor == "temperature":
            return {"intent": "GET_TEMP"}
        if sensor == "light":
            return {"intent": "GET_LIGHT"}
        if sensor == "motion":
            return {"intent": "GET_MOTION"}

    elif name == "get_status":
        return {"intent": "GET_STATUS"}

    return None


# =========================
# Analyse du message avec Gemini
# =========================

def build_contents(message, history):
    contents = []
    for h in (history or [])[-6:]:
        role = "user" if h.get("role") == "user" else "model"
        text = str(h.get("texte", ""))[:300]
        if not text:
            continue
        if not contents and role == "model":      # doit commencer par l'utilisateur
            continue
        contents.append(types.Content(role=role, parts=[types.Part(text=text)]))
    contents.append(types.Content(role="user", parts=[types.Part(text=message)]))
    return contents


def parse_llm(message, history=None, etat=""):
    if client is None:
        print("Erreur : GEMINI_API_KEY non configurée")
        return None
    try:
        response = client.models.generate_content(
            model=MODEL,
            contents=build_contents(message, history),
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM.format(etat=etat),
                tools=TOOLS,
                tool_config=types.ToolConfig(
                    function_calling_config=types.FunctionCallingConfig(mode="AUTO")
                ),
                temperature=0,
                max_output_tokens=200,
            ),
        )

        intents = []
        if response.candidates and response.candidates[0].content:
            for part in response.candidates[0].content.parts or []:
                if part.function_call:
                    intent = to_intent(part.function_call.name,
                                       dict(part.function_call.args or {}))
                    if intent:
                        intents.append(intent)
        if intents:
            return intents

        if response.text:
            return [{"intent": "CHAT", "text": response.text}]
        return [{"intent": "UNKNOWN"}]

    except Exception as e:
        print("Erreur LLM :", type(e).__name__, repr(e))
        return None