import { useState, useEffect, useCallback } from "react";
import { apiFetch } from "./useApi";

export function useInitialData(enabled = true) {
  const [shops, setShops] = useState([]);
  const [creators, setCreators] = useState([]);
  const [dbStatus, setDbStatus] = useState(null);

  const loadInitialData = useCallback(async () => {
    if (!enabled) return;
    try {
      const [dataShops, dataStatus] = await Promise.all([
        apiFetch("/shops", { cacheTtlMs: 0 }),
        apiFetch("/creators/data-status", { cacheTtlMs: 0 }),
      ]);
      setShops(dataShops.shops || dataShops || []);
      setCreators(dataStatus.creators || []);
      setDbStatus(dataStatus);
    } catch (e) {
      console.error("Error loading data:", e);
    }
  }, [enabled]);

  useEffect(() => {
    if (!enabled) {
      setShops([]);
      setCreators([]);
      setDbStatus(null);
      return;
    }
    loadInitialData();
  }, [enabled, loadInitialData]);

  return { shops, creators, dbStatus, loadInitialData };
}
