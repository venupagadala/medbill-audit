// The API takes a bearer token straight from the browser, so a script must be
// able to read it. Session storage keeps it to this tab and through a reload.
// Closing the tab normally removes it, but a browser that restores a closed
// window can bring it back, so this alone does not protect a shared computer.
const STORAGE_KEY = "medbill-session";

export function readToken(): string | undefined {
  return sessionStorage.getItem(STORAGE_KEY) ?? undefined;
}

export function saveToken(token: string) {
  sessionStorage.setItem(STORAGE_KEY, token);
}

export function forgetToken() {
  sessionStorage.removeItem(STORAGE_KEY);
}
