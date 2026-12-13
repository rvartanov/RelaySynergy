// Passkeys are always a second factor. Only the server grants a session.
const useDutch = navigator.language.toLowerCase().startsWith("nl");
function translateAuth() {
  if (!useDutch) return;
  document.documentElement.lang = "nl";
  const labels = {
    "gate-title": "Inloggen",
    "username-label": "Gebruikersnaam",
    "password-label": "Wachtwoord",
    "submit-password": "Verder",
    oauth: "Inloggen met ChatGPT",
    "totp-label": "Code uit je authenticator",
    "verify-code": "Bevestigen",
    "verify-key": "Gebruik een passkey",
    cancel: "Terug naar inloggen",
    settings: "Instellingen",
    "security-label": "Accountbeveiliging",
    "enroll-hint": "Voeg binnen vijf minuten na het inloggen een passkey toe. Je authenticator blijft werken. Andere sessies worden afgesloten.",
    enroll: "Passkey toevoegen",
    exit: "Uitloggen",
  };
  for (const [id, label] of Object.entries(labels))
    document.getElementById(id).textContent = label;
}

async function passkey(post, register) {
  const operation = register ? "register" : "verify";
  const base = "auth/passkey/" + operation;
  const opts = await post(base + "/options");
  // Native JSON conversion avoids losing binary fields or leaking credentials to a CDN.
  const key = window.PublicKeyCredential;
  const parse = register ? key?.parseCreationOptionsFromJSON : key?.parseRequestOptionsFromJSON;
  if (!parse)
    throw Error(useDutch ? "Gebruik een recente browser of je authenticator." : "Use a recent browser or your authenticator.");
  const params = { publicKey: parse.call(key, opts) };
  const credential = register ? await navigator.credentials.create(params) : await navigator.credentials.get(params);
  await post(base + "/finish", credential.toJSON());
}

function bindAuth(id, action, output = "error") {
  const element = $(id);
  const isForm = element.tagName === "FORM";
  const control = isForm ? element.querySelector("button") : element;
  element[isForm ? "onsubmit" : "onclick"] = async (e) => {
    e.preventDefault();
    if (control.disabled) return;
    control.disabled = true;
    $(output).textContent = "";
    try {
      await action();
    } catch (err) {
      $(output).textContent = useDutch ? ({
        "Sign-in failed. Check your details and try again.": "Inloggen mislukt. Controleer je gegevens en gebruik een nieuwe code.",
        "No passkey registered. Use your authenticator code.": "Nog geen passkey. Gebruik de code uit je authenticator.",
        "Sign out and sign in again to add a passkey.": "Log uit en opnieuw in om een passkey toe te voegen.",
        "Too many attempts. Try again later.": "Te veel pogingen. Probeer het later opnieuw.",
        "Owner sign-in has not been configured.": "De beheerder moet inloggen nog instellen.",
      }[err.message] || err.message) : err.message;
    } finally {
      control.disabled = false;
    }
  };
}

function showLogin(info, post) {
  translateAuth();
  const second = info.auth === "second";
  $("gate").hidden = false;
  $("primary").hidden = second;
  $("second").hidden = !second;
  $("oauth").hidden = !info.oidc;
  if (second) {
    $("gate-title").textContent = useDutch ? "Tweede stap" : "Two-step verification";
    $("otp").focus();
  }
  bindAuth("primary", async () => {
    await post("auth/password", {username: $("username").value, password: $("pass").value});
    $("pass").value = "";
    location.reload();
  });
  bindAuth("second", async () => {
    await post("auth/totp", {code: $("otp").value});
    location.reload();
  });
  bindAuth("verify-key", async () => {
    await passkey(post, false);
    location.reload();
  });
  bindAuth("cancel", async () => {
    await post("logout");
    location.reload();
  });
}

function showAccount(post) {
  translateAuth();
  bindAuth("enroll", async () => {
    await passkey(post, true);
    $("enroll-result").textContent = useDutch ? "Passkey toegevoegd." : "Passkey added.";
  }, "enroll-result");
}
