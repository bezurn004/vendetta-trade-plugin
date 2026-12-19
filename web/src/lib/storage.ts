/**
 * Browser storage keys moved from `vtrade.*` to `evo.*` with the rename to
 * EVO (decision 0017). This copies the old keys once, so trees that were
 * open stay open. A key that already exists under the new name is kept.
 */
const OLD = "vtrade.";
const NEW = "evo.";

export function copyOldStorage(storage: Storage = localStorage): number {
  let copied = 0;
  try {
    const keys: string[] = [];
    for (let i = 0; i < storage.length; i++) {
      const key = storage.key(i);
      if (key?.startsWith(OLD)) keys.push(key);
    }
    for (const key of keys) {
      const value = storage.getItem(key);
      const target = NEW + key.slice(OLD.length);
      if (value !== null && storage.getItem(target) === null) {
        storage.setItem(target, value);
        copied++;
      }
      storage.removeItem(key);
    }
  } catch {
    // Storage blocked or full: the trees still work, they start closed.
  }
  return copied;
}
