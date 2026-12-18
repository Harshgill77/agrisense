// Bump the version when the crop rules change, so results saved under older rules are not shown again.
// v2 (20 Nov 2026): empty land with weeds is no longer called Paddy.
// v3 (20 Nov 2026): confidence capped at the satellite rule's own level, never above 90%.
// v4 (20 Nov 2026): no Punjab statistics outside Punjab; harvested fields no longer show "Seedling".
// v5 (14 Dec 2026): November-December show the Rabi crop (young wheat), not the harvested paddy.
const CACHE_VERSION = "v5";
const CROP_KEY = `agrisense_crop_result_${CACHE_VERSION}`;
const MOISTURE_KEY = `agrisense_moisture_result_${CACHE_VERSION}`;

try {
  ["", "_v2", "_v3"].forEach((v) => {
    localStorage.removeItem(`agrisense_crop_result${v}`);
    localStorage.removeItem(`agrisense_moisture_result${v}`);
  });
} catch {
  /* storage blocked: nothing to clean up */
}

export function clearAllAnalysisCache(): void {
  try {
    [CROP_KEY, MOISTURE_KEY].forEach((key) => localStorage.removeItem(key));
  } catch {
    /* storage blocked */
  }
}

interface CachedAnalysis<T> {
  fieldId: string;
  result: T;
  cachedAt: string;
}

function readCache<T>(key: string, fieldId: string): T | null {
  try {
    const raw = localStorage.getItem(key);
    if (!raw) return null;

    const parsed = JSON.parse(raw) as CachedAnalysis<T> | T;
    if (parsed && typeof parsed === "object" && "fieldId" in parsed && "result" in parsed) {
      return parsed.fieldId === fieldId ? parsed.result : null;
    }

    return parsed as T;
  } catch {
    localStorage.removeItem(key);
    return null;
  }
}

function writeCache<T>(key: string, fieldId: string, result: T): void {
  const payload: CachedAnalysis<T> = {
    fieldId,
    result,
    cachedAt: new Date().toISOString(),
  };
  localStorage.setItem(key, JSON.stringify(payload));
}

export function getCachedCropResult(fieldId: string): any | null {
  return readCache<any>(CROP_KEY, fieldId);
}

export function setCachedCropResult(fieldId: string, result: any): void {
  writeCache(CROP_KEY, fieldId, result);
}

export function getCachedMoistureResult(fieldId: string): any | null {
  return readCache<any>(MOISTURE_KEY, fieldId);
}

export function setCachedMoistureResult(fieldId: string, result: any): void {
  writeCache(MOISTURE_KEY, fieldId, result);
}

export function hasCachedCropResult(fieldId: string): boolean {
  return getCachedCropResult(fieldId) !== null;
}

export function hasCachedMoistureResult(fieldId: string): boolean {
  return getCachedMoistureResult(fieldId) !== null;
}

export function clearAnalysisCacheForField(fieldId: string): void {
  [CROP_KEY, MOISTURE_KEY].forEach((key) => {
    try {
      const raw = localStorage.getItem(key);
      if (!raw) return;
      const parsed = JSON.parse(raw);
      if (parsed?.fieldId === fieldId) {
        localStorage.removeItem(key);
      }
    } catch {
      localStorage.removeItem(key);
    }
  });
}
