export class ApiError extends Error {}

export async function request(path, { method = "GET", body, raw = false, signal } = {}) {
  let response;
  try {
    response = await fetch(`/api${path}`, {
      method,
      signal,
      headers: body ? { "content-type": "application/json" } : {},
      body: body && JSON.stringify(body),
    });
  } catch (error) {
    if (error.name === "AbortError") throw error;
    throw new ApiError("Can't reach the server.");
  }
  if (response.status === 401) {
    location.replace("/login");
    throw new ApiError("Please sign in again.");
  }
  if (!response.ok) {
    const detail = await response.json().then((data) => data.detail, () => null);
    throw new ApiError(typeof detail === "string" ? detail : `The server answered ${response.status}.`);
  }
  if (raw) return response;
  return response.status === 204 ? null : response.json();
}
