/** Copy text and report whether it actually reached the clipboard. Browsers
 * refuse on insecure origins or without permission; callers must not claim
 * "copied" when it was not. */
export async function copyText(text: string): Promise<boolean> {
  try {
    if (!navigator.clipboard?.writeText) return false;
    await navigator.clipboard.writeText(text);
    return true;
  } catch {
    return false;
  }
}
