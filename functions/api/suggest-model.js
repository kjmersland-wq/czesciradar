// Cloudflare Pages Function: POST /api/suggest-model
// Env (Cloudflare Pages → Settings → Environment variables): GITHUB_TOKEN (secret), GITHUB_REPO ("owner/repo")
// Valgfritt: KV-binding SUGGESTION_EMAILS lagrer e-post privat (aldri i det offentlige Issuet).

const BRANDS = ["Roborock", "Dreame", "Xiaomi", "iRobot", "Ecovacs", "Annet"];
const MAX_BODY = 4096;

const msg = {
  ok: {
    pl: "Dziękujemy! Zgłoszenie przyjęte – dodamy ten model automatycznie w ciągu 24 godzin.",
    en: "Thank you! Your suggestion is in – we will add this model automatically within 24 hours.",
  },
  invalid: {
    pl: "Sprawdź dane: wpisz samą nazwę modelu (litery i cyfry, bez linków).",
    en: "Please check the form: enter just the model name (letters and numbers, no links).",
  },
  server: {
    pl: "Coś poszło nie tak po naszej stronie. Spróbuj ponownie za chwilę.",
    en: "Something went wrong on our side. Please try again shortly.",
  },
};

const json = (status, body) =>
  new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" },
  });
const reply = (status, key, extra = {}) => json(status, { ok: status < 300, message_pl: msg[key].pl, message_en: msg[key].en, ...extra });

export function norm(s) {
  return String(s || "")
    .toLowerCase()
    .replace(/ł/g, "l")
    .normalize("NFD")
    .replace(/[̀-ͯ]/g, "")
    .replace(/\+/g, "plus")
    .replace(/[^a-z0-9]+/g, "");
}

const BAD = /https?:|ftp:|www\.|[<>{}`\\|$;=@]|&#|javascript:|\.(com|pl|net|org|ru|io|de|eu|xyz|info)\b/i;
const MODEL_RE = /^[\p{L}\p{N}][\p{L}\p{N} .+\-\/]{1,59}$/u;
const EMAIL_RE = /^[^\s@<>]{1,64}@[^\s@<>]{1,60}\.[^\s@<>]{2,20}$/;

export function validate(input) {
  const brand = BRANDS.find((b) => b.toLowerCase() === String(input.brand || "").trim().toLowerCase());
  const model = String(input.model || "").replace(/\s+/g, " ").trim();
  const email = String(input.email || "").trim();
  if (!brand) return { error: "brand" };
  if (!MODEL_RE.test(model) || BAD.test(model) || !/\p{L}|\p{N}/u.test(model) || !/\d/.test(model) && model.length < 3) return { error: "model" };
  if (email && (email.length > 120 || !EMAIL_RE.test(email))) return { error: "email" };
  return { brand, model, email };
}

// Finnes modellen allerede? Sammenligner mot dist/models.json (servert som /models.json)
export function findExisting(models, brand, model) {
  const strip = (s) => norm(s).replace(/^(robotvacuum|roomba)/, "");
  const target = strip(model);
  const hit = (list) => list.find((m) => strip(m.name) === target);
  const sameBrand = models.filter((m) => brand === "Annet" || m.brand.toLowerCase() === brand.toLowerCase());
  // "Annet"/feil merke: modellnavnet kan inneholde merket ("Xiaomi Robot Vacuum X10+")
  const prefixed = models.find((m) => norm(model).startsWith(norm(m.brand)) && strip(norm(model).slice(norm(m.brand).length)) === strip(m.name));
  return hit(sameBrand) || prefixed;
}

async function loadModels(request, env) {
  try {
    const url = new URL("/models.json", request.url);
    const res = env.ASSETS ? await env.ASSETS.fetch(url) : await fetch(url);
    return res.ok ? await res.json() : [];
  } catch {
    return [];
  }
}

const gh = (env, path, init = {}) =>
  fetch(`https://api.github.com/repos/${env.GITHUB_REPO}${path}`, {
    ...init,
    headers: {
      Authorization: `Bearer ${env.GITHUB_TOKEN}`,
      Accept: "application/vnd.github+json",
      "X-GitHub-Api-Version": "2022-11-28",
      "User-Agent": "czesciradar-suggest",
      "Content-Type": "application/json",
    },
  });

export async function onRequestPost({ request, env }) {
  // Samme opprinnelse (hvis Origin er sendt) + liten kropp
  const origin = request.headers.get("Origin");
  if (origin && new URL(origin).host !== new URL(request.url).host) return reply(403, "invalid");
  const raw = await request.text();
  if (raw.length > MAX_BODY) return reply(413, "invalid");

  let input;
  try {
    input = JSON.parse(raw);
    if (!input || typeof input !== "object") throw new Error("bad");
  } catch {
    return reply(400, "invalid");
  }

  // Honeypot: boter fyller ut skjulte felt. Svar "ok" uten å gjøre noe.
  if (String(input.website || "").trim() !== "") return reply(200, "ok");

  const v = validate(input);
  if (v.error) return reply(400, "invalid", { field: v.error });

  const existing = findExisting(await loadModels(request, env), v.brand, v.model);
  if (existing) return json(200, { ok: true, status: "exists", url: `/model/${existing.slug}/`, message_pl: "Ten model już jest na stronie.", message_en: "This model is already on the site." });

  if (!env.GITHUB_TOKEN || !env.GITHUB_REPO) return reply(500, "server");

  const title = `Model suggestion: ${v.brand} ${v.model}`;
  try {
    // Unngå duplikat-issues
    const open = await gh(env, "/issues?labels=model-suggestion&state=open&per_page=100");
    if (open.ok) {
      const list = await open.json();
      if (Array.isArray(list) && list.some((i) => norm(i.title) === norm(title))) return json(200, { ok: true, status: "queued", message_pl: msg.ok.pl, message_en: msg.ok.en });
    }
    const wantsEmail = v.email !== "";
    const res = await gh(env, "/issues", {
      method: "POST",
      body: JSON.stringify({
        title,
        labels: ["model-suggestion"],
        // E-post skrives ALDRI hit (issues kan være offentlige)
        body: `brand: ${v.brand}\nmodel: ${v.model}\nnotify: ${wantsEmail ? "yes" : "no"}\n\n_Automatisk forslag fra czesciradar.com_`,
      }),
    });
    if (!res.ok) return reply(502, "server");
    if (wantsEmail && env.SUGGESTION_EMAILS) {
      const issue = await res.json();
      await env.SUGGESTION_EMAILS.put(`issue:${issue.number}`, JSON.stringify({ email: v.email, brand: v.brand, model: v.model }), { expirationTtl: 60 * 60 * 24 * 90 });
    }
  } catch {
    return reply(502, "server");
  }
  return json(200, { ok: true, status: "queued", message_pl: msg.ok.pl, message_en: msg.ok.en });
}

export const onRequest = () => json(405, { ok: false, message_pl: "Metoda niedozwolona.", message_en: "Method not allowed." });
