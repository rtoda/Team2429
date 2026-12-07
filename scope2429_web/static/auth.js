// The Admin button at the top right of every page: a visitor sees "Admin" (it opens the e-mail sign-in), a signed-in admin sees their address and
// "Log out".  Everything else on the site works without signing in; the server decides what each person may change.
function renderAuth(me) {
  const box = document.getElementById("authbox");
  if (!box) return;
  box.textContent = "";
  const link = (href, text, cls) => { const a = document.createElement("a"); a.href = href; a.textContent = text; a.className = cls; return a; };
  if (me && me.admin) {
    const who = document.createElement("span");
    who.className = "dim"; who.textContent = me.user && me.user !== "dev" ? (me.name || me.user) + " (admin)" : "admin";
    if (me.name && me.name !== me.user) who.title = me.user;
    box.append(who, link("/logout", "Log out", "btn secondary"));
  } else {
    box.append(link("/login?next=" + encodeURIComponent(location.pathname + location.search), "Admin", "btn secondary"));
  }
}
