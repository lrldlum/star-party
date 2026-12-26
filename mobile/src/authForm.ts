/** Client-side checks for the Star Party Home + Login forms. */

export function loginIdentityError(identity: string): string {
  const value = identity.trim();
  if (!value) return "Enter your email or username.";
  if (value.length < 2) return "Enter your email or username.";
  return "";
}

export function loginPasswordError(password: string): string {
  if (!password) return "Enter your password.";
  return "";
}

export function signupNameError(name: string): string {
  const value = name.trim();
  if (value.length < 2) return "Enter a display name with at least 2 characters.";
  if (value.length > 80) return "Display name must be 80 characters or fewer.";
  return "";
}

export function signupEmailError(email: string): string {
  const value = email.trim();
  if (!value) return "Enter an email address.";
  if (!value.includes("@") || value.startsWith("@") || value.endsWith("@")) return "Enter an email address.";
  return "";
}

export function signupPasswordError(password: string): string {
  if (password.length < 8) return "Password must be at least 8 characters.";
  if (password.length > 200) return "Password must be 200 characters or fewer.";
  return "";
}

export function signupConfirmError(password: string, confirm: string): string {
  if (!confirm) return "Confirm your password.";
  if (password !== confirm) return "Passwords do not match.";
  return "";
}

export function passwordHint(): string {
  return "Use at least 8 characters.";
}
