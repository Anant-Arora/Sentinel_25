import { useState, useEffect } from "react";
import { supabase } from "@/integrations/supabase/client";

const DEMO_USER_STORAGE_KEY = "callguard_demo_user_id";
const DEMO_USER_ID = "a1b2c3d4-e5f6-7890-abcd-ef1234567890";

export type AuthUser = { id: string } | null;

export function useAuth() {
  const [user, setUser] = useState<AuthUser>(null);
  const [isDemo, setIsDemo] = useState(false);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    let mounted = true;

    async function init() {
      const demoId = localStorage.getItem(DEMO_USER_STORAGE_KEY);
      if (demoId) {
        if (mounted) {
          setUser({ id: demoId });
          setIsDemo(true);
        }
        setLoading(false);
        return;
      }

      const {
        data: { user: supabaseUser },
      } = await supabase.auth.getUser();
      if (mounted) {
        setUser(supabaseUser ? { id: supabaseUser.id } : null);
        setIsDemo(false);
      }
      setLoading(false);
    }

    init();
    return () => {
      mounted = false;
    };
  }, []);

  return { user, isDemo, loading };
}

export function setDemoUser(): void {
  localStorage.setItem(DEMO_USER_STORAGE_KEY, DEMO_USER_ID);
  window.dispatchEvent(new Event("storage"));
}

export function clearDemoUser(): void {
  localStorage.removeItem(DEMO_USER_STORAGE_KEY);
  window.dispatchEvent(new Event("storage"));
}

export function isDemoUser(): boolean {
  return !!localStorage.getItem(DEMO_USER_STORAGE_KEY);
}
