import React, { useState, useEffect } from "react";
import { useAppContext } from "../context/AppContext";
import { apiFetch, apiPostForm } from "../hooks/useApi";
import { getLatestSubmittableDate } from "../utils/datePeriods";

export default function UploadCard() {
  const { sortedShops, shops, loadInitialData } = useAppContext();
  const [file, setFile] = useState(null);
  const [reportDate, setReportDate] = useState(() => getLatestSubmittableDate());
  const [selectedShop, setSelectedShop] = useState("");
  const [uploadUser, setUploadUser] = useState("");
  const [loading, setLoading] = useState(false);
  const [shopSearch, setShopSearch] = useState("");
  const [showDropdown, setShowDropdown] = useState(false);

  useEffect(() => {
    if (selectedShop) {
      const shopObj = shops.find((s) => s.shop_name === selectedShop);
      if (shopObj) setUploadUser(shopObj.user_name);
    } else {
      setUploadUser("");
    }
  }, [selectedShop, shops]);

  const filteredShops = sortedShops.filter((s) =>
    s.shop_name.toLowerCase().includes(shopSearch.toLowerCase())
  );

  const selectShop = (shop) => {
    setSelectedShop(shop.shop_name);
    setShopSearch("");
    setShowDropdown(false);
  };

  const findExactShop = (query) => {
    const normalizedQuery = query.trim().toLowerCase();
    if (!normalizedQuery) return null;

    return sortedShops.find(
      (shop) => shop.shop_name.toLowerCase() === normalizedQuery
    ) || null;
  };

  const handleShopKeyDown = (event) => {
    if (event.key === "Escape") {
      setShowDropdown(false);
      return;
    }

    if (event.key !== "Enter" || !showDropdown) return;

    event.preventDefault();
    const normalizedSearch = shopSearch.trim().toLowerCase();
    const matchedShop = filteredShops.find(
      (shop) => shop.shop_name.toLowerCase() === normalizedSearch
    ) || filteredShops[0];

    if (matchedShop) selectShop(matchedShop);
  };

  const handleShopBlur = () => {
    const matchedShop = !selectedShop ? findExactShop(shopSearch) : null;
    if (matchedShop) {
      selectShop(matchedShop);
      return;
    }

    setShowDropdown(false);
  };

  const doUpload = async (shopName) => {
    const formData = new FormData();
    formData.append("file", file);
    formData.append("report_date", reportDate);
    formData.append("shop_name", shopName);

    setLoading(true);
    try {
      await apiPostForm("/videos/import", formData);
      alert("Upload successful!");
      loadInitialData();
    } catch (e) {
      alert("Error: " + e.message);
    } finally {
      setLoading(false);
    }
  };

  const handleUpload = async () => {
    const matchedShop = !selectedShop ? findExactShop(shopSearch) : null;
    const shopName = selectedShop || matchedShop?.shop_name || "";

    if (!file || !reportDate || !shopName) {
      return alert("Please select Shop, Date and File!");
    }

    if (matchedShop) selectShop(matchedShop);

    // Check if data already exists
    try {
      const check = await apiFetch(
        `/videos/check-exists?shop_name=${encodeURIComponent(shopName)}&report_date=${reportDate}`
      );
      if (check.exists) {
        const confirmed = window.confirm(
          `⚠️ Data already exists for [${shopName}] on [${reportDate}] (${check.count} records).\n\nDo you want to overwrite?`
        );
        if (!confirmed) return;
      }
    } catch {
      // If check fails, proceed with upload anyway
    }

    await doUpload(shopName);
  };

  return (
    <div className="card" style={showDropdown ? { zIndex: 100 } : {}}>
      <div className="card-title">Import Daily Data</div>
      <div className="upload-form">
        <div>
          <label className="label">Report Date</label>
          <input
            type="date"
            value={reportDate}
            onChange={(e) => setReportDate(e.target.value)}
            className="input"
          />
        </div>
        <div style={{ position: "relative" }}>
          <label className="label">Select Shop</label>
          <input
            type="text"
            value={selectedShop || shopSearch}
            onChange={(e) => {
              setShopSearch(e.target.value);
              setSelectedShop("");
              setShowDropdown(true);
            }}
            onFocus={() => setShowDropdown(true)}
            onKeyDown={handleShopKeyDown}
            onBlur={handleShopBlur}
            placeholder="Type to search shop..."
            className="input"
            style={{ width: "180px" }}
          />
          {showDropdown && (
            <div className="searchable-dropdown">
              {filteredShops.length === 0 ? (
                <div className="dropdown-item dropdown-empty">No shop found</div>
              ) : (
                filteredShops.map((s) => (
                  <div
                    key={s.shop_name}
                    className={`dropdown-item ${selectedShop === s.shop_name ? "active" : ""}`}
                    onMouseDown={() => selectShop(s)}
                  >
                    {s.shop_name}
                    <span className="dropdown-sub">{s.user_name}</span>
                  </div>
                ))
              )}
            </div>
          )}
        </div>
        <div>
          <label className="label">Seller (Auto)</label>
          <input
            type="text"
            value={uploadUser}
            readOnly
            className="input"
            style={{ background: "rgba(255,255,255,0.02)", color: "#64748b", width: "120px" }}
          />
        </div>
        <div style={{ flex: 1 }}>
          <label className="label">Excel/CSV File</label>
          <input type="file" onChange={(e) => setFile(e.target.files[0])} style={{ padding: 5, fontSize: 13 }} />
        </div>
        <button onClick={handleUpload} className="btn btn-primary" disabled={loading}>
          {loading ? "Processing..." : "Import Data"}
        </button>
      </div>
    </div>
  );
}
