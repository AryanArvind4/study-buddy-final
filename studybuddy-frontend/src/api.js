// Shared API access: one base URL, cookies always included, errors normalised.
export const API_BASE = process.env.REACT_APP_API_URL || 'https://study-buddy-final.onrender.com';

export class ApiError extends Error {
  constructor(message, status) {
    super(message);
    this.status = status;
  }
}

export async function api(path, { method = 'GET', body } = {}) {
  let res;
  try {
    res = await fetch(`${API_BASE}${path}`, {
      method,
      credentials: 'include',
      headers: body !== undefined ? { 'Content-Type': 'application/json' } : undefined,
      body: body !== undefined ? JSON.stringify(body) : undefined,
    });
  } catch {
    throw new ApiError('Could not reach StudyBuddy. Check your connection and try again.', 0);
  }
  let data = {};
  try {
    data = await res.json();
  } catch {
    // Non-JSON response; fall through with empty data.
  }
  if (!res.ok) {
    throw new ApiError(data.error || 'Something went wrong. Please try again.', res.status);
  }
  return data;
}

export const NTHU_EMAIL_HINT = 'Use your NTHU email address (ending in nthu.edu.tw).';

/**
 * Same rule as the backend: name@nthu.edu.tw or name@<subdomain>.nthu.edu.tw
 * (students: gapp.nthu.edu.tw; staff: nthu.edu.tw, mx.nthu.edu.tw or a department).
 */
export function isValidNthuEmail(email) {
  if (typeof email !== 'string') return false;
  const value = email.trim().toLowerCase();
  const parts = value.split('@');
  if (value.length > 254 || parts.length !== 2) return false;
  const [local, domain] = parts;
  if (!/^[a-z0-9._%+-]{1,64}$/.test(local)) return false;
  if (domain === 'nthu.edu.tw') return true;
  return domain.endsWith('.nthu.edu.tw') && /^[a-z0-9.-]+$/.test(domain)
    && !domain.includes('..') && !/^[.-]/.test(domain);
}
