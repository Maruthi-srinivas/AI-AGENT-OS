let accessToken: string | null = null;
let email: string | null = null;

export function getAccessToken(): string | null {
  return accessToken;
}

export function getEmail(): string | null {
  return email;
}

export function setSession(token: string, userEmail?: string): void {
  accessToken = token;
  if (userEmail) email = userEmail;
}

export function clearSession(): void {
  accessToken = null;
  email = null;
}

export function isSignedIn(): boolean {
  return Boolean(accessToken);
}
