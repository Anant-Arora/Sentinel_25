import { supabase } from "@/integrations/supabase/client";

export const API_BASE_URL = import.meta.env.VITE_API_URL || "http://localhost:8000";

async function getAuthHeader(): Promise<Record<string, string>> {
  try {
    const { data: { session } } = await supabase.auth.getSession();
    if (session?.access_token) {
      return { Authorization: `Bearer ${session.access_token}` };
    }
  } catch {}
  return {};
}

export async function apiPost<T>(path: string, body?: any, init?: RequestInit): Promise<T> {
  const headers: HeadersInit = {
    "Content-Type": "application/json",
    ...(await getAuthHeader()),
    ...(init?.headers || {}),
  };
  const res = await fetch(`${API_BASE_URL}${path}`, {
    method: "POST",
    headers,
    body: body ? JSON.stringify(body) : undefined,
    ...init,
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `Request failed: ${res.status}`);
  }
  return (await res.json()) as T;
}

export async function apiGet<T>(path: string, init?: RequestInit): Promise<T> {
  const headers: HeadersInit = {
    ...(await getAuthHeader()),
    ...(init?.headers || {}),
  };
  const res = await fetch(`${API_BASE_URL}${path}`, {
    method: "GET",
    headers,
    ...init,
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `Request failed: ${res.status}`);
  }
  return (await res.json()) as T;
}

// Call initiation API toward backend audio/twilio services
export async function initiateCall(params: { userId: string; phoneNumber: string }) {
  // Prefer audio service start-call which returns websocket url
  try {
    return await apiPost<{ call_id: string; websocket_url: string; status: string }>(
      "/api/audio/start-call",
      { user_id: params.userId, phone_number: params.phoneNumber }
    );
  } catch (e) {
    // Fallback: twilio make-call if configured
    return await apiPost<{ call_sid: string; status: string }>(
      "/api/twilio/make-call",
      { to_number: params.phoneNumber, from_number: "", user_id: params.userId }
    );
  }
}


