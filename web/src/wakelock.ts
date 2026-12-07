// Keeps the screen on during the call (Screen Wake Lock), if the browser allows it.

let wake: WakeLockSentinel | null = null;

export async function keepScreenOn(): Promise<void> {
  try { wake = await navigator.wakeLock.request("screen"); } catch { /* not supported */ }
}

export function releaseScreen(): void {
  try { if (wake) void wake.release(); } catch { /* same */ }
  wake = null;
}
