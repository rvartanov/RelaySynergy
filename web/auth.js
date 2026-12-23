// Passkeys are always a second factor. Only the server grants a session.
// Translates the sign-in form; the English text in the page is the catalogue key.
function translateAuth() {
  document.documentElement.lang = i18n.lang;
  for (const id of ["gate-title", "username-label", "password-label", "submit-password", "oauth",
    "totp-label", "verify-code", "verify-key", "cancel", "settings", "exit", "part-of"]) {
    const el = document.getElementById(id);
    el.dataset.en ??= el.textContent.trim();
    el.textContent = t(el.dataset.en);
  }
}

async function passkey(post, register, code) {
  const operation = register ? "register" : "verify";
  const base = "auth/passkey/" + operation;
  const opts = await post(base + "/options", register ? { code } : {});
  // Native JSON conversion avoids losing binary fields or leaking credentials to a CDN.
  const key = window.PublicKeyCredential;
  const parse = register ? key?.parseCreationOptionsFromJSON : key?.parseRequestOptionsFromJSON;
  if (!parse)
    throw Error(t("Use a recent browser or your authenticator."));
  const params = { publicKey: parse.call(key, opts) };
  if (!register) {
    await post(base + "/finish", (await navigator.credentials.get(params)).toJSON());
    return;
  }
  // The code is used up by now, so whatever goes wrong here takes a new one.
  const credential = await navigator.credentials.create(params).catch(() => null);
  if (!credential) throw Error("Passkey not added. Wait for a new code and try again.");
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
      $(output).textContent = t(err.message);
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
    $("gate-title").textContent = t("Two-step verification");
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

function showAccount() {
  // Account security lives in Settings.
  translateAuth();
}
