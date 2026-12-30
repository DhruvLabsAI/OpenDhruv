const form = document.getElementById("login");
const error = document.getElementById("error");

fetch("/healthz").then((r) => r.json()).then(({ name }) => { document.getElementById("name").textContent = name; }, () => {});

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  error.textContent = "";
  const button = form.querySelector("button");
  button.disabled = true;
  try {
    const response = await fetch("/api/login", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ token: form.token.value.trim() }),
    });
    if (response.ok) return location.replace("/");
    error.textContent = "That access token is not right.";
  } catch {
    error.textContent = "Can't reach the server.";
  }
  button.disabled = false;
});
