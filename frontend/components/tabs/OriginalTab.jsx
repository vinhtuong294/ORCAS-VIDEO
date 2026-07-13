import React, { useMemo, useState, useEffect, useRef } from "react";
import { useAppContext } from "../../context/AppContext";
import { apiFetch } from "../../hooks/useApi";
import { useTableView } from "../../hooks/useTableView";
import { SortableHeader, TablePagination } from "../shared/TableControls";

export default function OriginalTab({ startDate, endDate, onStartDateChange, onEndDateChange }) {
  const { dashboardUserFilter, predictShopFilter } = useAppContext();
  const [results, setResults] = useState([]);
  const [loading, setLoading] = useState(false);
  const [search, setSearch] = useState("");
  const debounceRef = useRef(null);
  const sortAccessors = useMemo(() => ({
    vv: "vv",
    likes: "likes",
    orders: "orders",
    video_items_sold: "video_items_sold",
    click_through_rate: "click_through_rate",
    v_to_l_rate: "v_to_l_rate",
    video_finish_rate: "video_finish_rate",
    click_to_order_rate: "click_to_order_rate",
  }), []);
  const table = useTableView(results, {
    defaultPageSize: 25,
    sortAccessors,
    resetKey: `original-${startDate}-${endDate}-${dashboardUserFilter.join("|")}-${predictShopFilter}-${search}-${results.length}`,
  });

  useEffect(() => {
    if (!startDate || !endDate) {
      setResults([]);
      return;
    }

    if (debounceRef.current) clearTimeout(debounceRef.current);
    debounceRef.current = setTimeout(() => {
      setLoading(true);
      const params = [];
      if (startDate) params.push(`start_date=${startDate}`);
      if (endDate) params.push(`end_date=${endDate}`);
      if (dashboardUserFilter.length > 0) params.push(`user_name=${dashboardUserFilter.join(",")}`);
      if (predictShopFilter && predictShopFilter !== "ALL") params.push(`shop_name=${predictShopFilter}`);
      if (search.trim()) params.push(`search=${encodeURIComponent(search.trim())}`);

      apiFetch(`/videos/original-detail?${params.join("&")}`)
        .then((data) => setResults(data.results || []))
        .catch(() => setResults([]))
        .finally(() => setLoading(false));
    }, 300);

    return () => { if (debounceRef.current) clearTimeout(debounceRef.current); };
  }, [startDate, endDate, dashboardUserFilter, predictShopFilter, search]);

  return (
    <>
      <div className="card mb-20">
        <div className="flex gap-20 items-end flex-wrap">
          <div style={{ flex: 1 }}>
            <label className="label">Search Product / Video ID</label>
            <input
              type="text"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search by product name or video ID..."
              className="search-input"
            />
          </div>
        </div>
      </div>

      <div className="table-container">
        <table>
          <thead>
            <tr>
              <th className="th">Seller</th>
              <th className="th">Shop</th>
              <th className="th">Account</th>
              <th className="th">Video ID</th>
              <th className="th">Product</th>
              <th className="th">Post Time</th>
              <SortableHeader sortKey="vv" sortState={table.sortState} onSort={table.toggleSort}>VV</SortableHeader>
              <SortableHeader sortKey="likes" sortState={table.sortState} onSort={table.toggleSort}>Likes</SortableHeader>
              <SortableHeader sortKey="orders" sortState={table.sortState} onSort={table.toggleSort}>Orders</SortableHeader>
              <SortableHeader sortKey="video_items_sold" sortState={table.sortState} onSort={table.toggleSort}>Sold</SortableHeader>
              <SortableHeader sortKey="click_through_rate" sortState={table.sortState} onSort={table.toggleSort}>CTR</SortableHeader>
              <SortableHeader sortKey="v_to_l_rate" sortState={table.sortState} onSort={table.toggleSort}>VTL</SortableHeader>
              <SortableHeader sortKey="video_finish_rate" sortState={table.sortState} onSort={table.toggleSort}>VFR</SortableHeader>
              <SortableHeader sortKey="click_to_order_rate" sortState={table.sortState} onSort={table.toggleSort}>CTOR</SortableHeader>
              <th className="th">Report Date</th>
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td colSpan={15} className="td text-center text-muted">Loading...</td></tr>
            ) : results.length === 0 ? (
              <tr><td colSpan={15} className="td text-center text-muted">No data. Select dates to view.</td></tr>
            ) : (
              table.pageRows.map((r, i) => (
                <tr key={i} className="tr-hover">
                  <td className="td font-bold text-primary">{r.user_name}</td>
                  <td className="td text-muted">{r.shop_name}</td>
                  <td className="td">{r.creator_name}</td>
                <td className="td" style={{ fontSize: 12 }}>{r.video_id}</td>
                  <td className="td">{r.product}</td>
                  <td className="td">{r.time}</td>
                  <td className="td">{r.vv?.toLocaleString()}</td>
                  <td className="td">{r.likes?.toLocaleString()}</td>
                  <td className="td">{r.orders}</td>
                  <td className="td">{r.video_items_sold}</td>
                  <td className="td">{r.click_through_rate}</td>
                  <td className="td">{r.v_to_l_rate}</td>
                  <td className="td">{r.video_finish_rate}</td>
                  <td className="td">{r.click_to_order_rate}</td>
                  <td className="td">{r.report_date}</td>
                </tr>
              ))
            )}
          </tbody>
        </table>
        <TablePagination
          page={table.page}
          pageSize={table.pageSize}
          pageSizeOptions={table.pageSizeOptions}
          pageStart={table.pageStart}
          pageEnd={table.pageEnd}
          totalRows={table.totalRows}
          totalPages={table.totalPages}
          onPageChange={table.setPage}
          onPageSizeChange={table.setPageSize}
        />
      </div>
    </>
  );
}
