// The API takes a bearer token straight from the browser, so a script must be
// able to read it. Session storage keeps it to this tab: it survives a reload,
// and closing the tab removes it, which matters on a shared computer.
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
