"use client";

import { useEffect } from "react";

/** Run `fn` now and then every `ms` milliseconds (null = run once, no polling). */
export function usePolling(fn: () => void | Promise<void>, ms: number | null) {
  useEffect(() => {
    const first = setTimeout(fn, 0);
    const timer = ms === null ? undefined : setInterval(fn, ms);
    return () => {
      clearTimeout(first);
      if (timer) clearInterval(timer);
    };
  }, [fn, ms]);
}
