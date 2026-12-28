/**
 * Loads that can overlap, shown in the order they were asked for: an answer
 * that arrives after a newer one was asked for is dropped, so a slow old list
 * never replaces a fresh one.
 */
export function newestOnly<T>() {
  let asked = 0;
  return async (load: () => Promise<T>, show: (value: T) => void): Promise<void> => {
    const mine = ++asked;
    try {
      const value = await load();
      if (mine === asked) show(value);
    } catch (e) {
      if (mine === asked) throw e;
    }
  };
}
