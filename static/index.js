const CLE = "homy_conversations";
const e = id => document.getElementById(id);
const messagesEl = e("messages"), listeEl = e("liste"), input = e("input"), bouton = e("envoyer");
let chats = [], courant = null;
try { chats = JSON.parse(localStorage.getItem(CLE) || "[]"); } catch (e) { chats = []; }
function sauver() { try { localStorage.setItem(CLE, JSON.stringify(chats)); } catch (e) {} }
function chatCourant() { return chats.find(c => c.id === courant); }
function nouveau() {
  const existant = chats.find(c => c.messages.length === 0);  
  if (existant) { courant = existant.id; }
  else {
    const c = { id: Date.now().toString(36), titre: "Nouvelle conversation", messages: [] };
    chats.unshift(c); courant = c.id; sauver();
  }
  afficher();
}
function supprimer(id) {
  chats = chats.filter(c => c.id !== id); sauver();
  if (courant === id) courant = chats.length ? chats[0].id : null;
  if (!courant) nouveau(); else afficher();
}
function bulle(texte, role) {
  const d = document.createElement("div");
  d.className = "msg " + role;
  d.textContent = texte;
  messagesEl.appendChild(d);
  messagesEl.scrollTop = messagesEl.scrollHeight;
  return d;
}
function accueil() {
  const a = document.createElement("div");
  a.className = "accueil";
  a.innerHTML = `<img src="/static/Homy.jpeg" alt="Logo Homy">
    <h2>Bonjour, je suis Homy</h2>
    <div>Demandez-moi de contrôler vos appareils ou de lire les capteurs.</div>
    <div class="suggestions"></div>`;
  const s = a.querySelector(".suggestions");
  ["Allume la lumière du salon", "Quelle est la température ?", "Éteins le ventilateur"].forEach(t => {
    const b = document.createElement("button"); b.textContent = t;
    b.onclick = () => { input.value = t; envoyer(); };
    s.appendChild(b);
  });
  messagesEl.appendChild(a);
}
function afficher() {
  listeEl.innerHTML = "";
  chats.forEach(c => {
    const li = document.createElement("li");
    if (c.id === courant) li.className = "actif";
    const o = document.createElement("button");
    o.className = "ouvrir"; o.textContent = c.titre;
    o.onclick = () => { courant = c.id; afficher(); e("barre").classList.remove("ouvert"); };
    const x = document.createElement("button");
    x.className = "suppr"; x.textContent = "×"; x.setAttribute("aria-label", "Supprimer la conversation");
    x.onclick = () => supprimer(c.id);
    li.append(o, x); listeEl.appendChild(li);
  });
  messagesEl.innerHTML = "";
  const c = chatCourant();
  if (!c || c.messages.length === 0) accueil();
  else c.messages.forEach(m => bulle(m.texte, m.role));
}
async function envoyer() {
  const texte = input.value.trim();
  if (!texte || bouton.disabled) return;
  const c = chatCourant();
  if (c.messages.length === 0) {
    c.titre = texte.length > 32 ? texte.slice(0, 32) + "…" : texte;
    messagesEl.innerHTML = "";
  }
  c.messages.push({ role: "user", texte }); sauver();
  bulle(texte, "user"); input.value = ""; bouton.disabled = true;
  listeEl.querySelector(".actif .ouvrir").textContent = c.titre;
  const attente = bulle("Homy réfléchit…", "bot");
  let reponse;
  try {
    const res = await fetch("/chat", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ message: texte })
    });
    const data = await res.json();
    reponse = data.reponse || "Je n’ai pas de réponse pour le moment.";
  } catch (e) {
    reponse = "Le serveur ne répond pas.";
  }
  attente.textContent = reponse;
  c.messages.push({ role: "bot", texte: reponse }); sauver();
  bouton.disabled = false; input.focus();
}

bouton.onclick = envoyer;
input.addEventListener("keydown", e => { if (e.key === "Enter") envoyer(); });
e("nouveau").onclick = () => { nouveau(); e("barre").classList.remove("ouvert"); input.focus(); };
e("menu").onclick = () => e("barre").classList.toggle("ouvert");

if (chats.length) courant = chats[0].id;
nouveau();