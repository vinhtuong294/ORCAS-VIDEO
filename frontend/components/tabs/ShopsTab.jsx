import React, { useState, useEffect, useCallback, useMemo } from "react";
import { createPortal } from "react-dom";
import { useAppContext } from "../../context/AppContext";
import { apiFetch, apiPost } from "../../hooks/useApi";
import { USERS } from "../../utils/constants";
import { useTableView } from "../../hooks/useTableView";
import { TablePagination } from "../shared/TableControls";

const STATUS_STYLES = {
  active:  { background: "rgba(34,197,94,0.12)",  color: "#22c55e", border: "1px solid rgba(34,197,94,0.25)" },
  pending: { background: "rgba(251,146,60,0.12)", color: "#fb923c", border: "1px solid rgba(251,146,60,0.25)" },
  die:     { background: "rgba(239,68,68,0.12)",  color: "#ef4444", border: "1px solid rgba(239,68,68,0.25)" },
};

const STATUS_LABELS = {
  active: "Active",
  pending: "Pending",
  die: "Die",
};

const TAB_STYLE = (active) => ({
  padding: "9px 22px",
  fontSize: 15,
  fontWeight: 950,
  color: active ? "#38bdf8" : "#cbd5e1",
  background: active ? "rgba(56,189,248,0.10)" : "transparent",
  border: "none",
  borderBottom: active ? "3px solid #38bdf8" : "3px solid transparent",
  borderRadius: "8px 8px 0 0",
  cursor: "pointer",
  letterSpacing: "0.01em",
  transition: "color 0.15s, background 0.15s, border-color 0.15s",
});

const EMPTY_USER_FORM = {
  full_name: "",
  username: "",
  email: "",
  role: "user",
  seller_name: "",
  approval_status: "approved",
  password: "",
};

function formatUpdatedAt(value) {
  if (!value) return "-";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? String(value) : date.toLocaleString("en-US");
}

function StatusBadge({ status }) {
  const value = STATUS_STYLES[status] ? status : "active";
  return (
    <span className="manage-status-badge" style={STATUS_STYLES[value]}>
      {STATUS_LABELS[value]}
    </span>
  );
}

function ManageFormModal({ title, onClose, children }) {
  useEffect(() => {
    const handleKeyDown = (event) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [onClose]);

  return createPortal(
    <div className="manage-modal-backdrop" role="presentation" onMouseDown={onClose}>
      <section
        className="manage-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="manage-modal-title"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <div className="manage-modal-header">
          <h2 id="manage-modal-title">{title}</h2>
          <button type="button" className="account-modal-close" onClick={onClose} aria-label="Close">
            ×
          </button>
        </div>
        {children}
      </section>
    </div>,
    document.body
  );
}

export default function ShopsTab() {
  const { authUser } = useAppContext();
  const [innerTab, setInnerTab] = useState("shop");
  const [sellerOptions, setSellerOptions] = useState([]);
  const isAdmin = authUser?.role === "admin";
  const isLead = authUser?.role === "lead";

  useEffect(() => {
    if (!isAdmin) setInnerTab("shop");
  }, [isAdmin]);

  useEffect(() => {
    if (isLead) {
      setSellerOptions([]);
      return;
    }
    if (!isAdmin) {
      setSellerOptions([authUser?.seller_name].filter(Boolean));
      return;
    }
    apiFetch("/auth/sellers", { cacheTtlMs: 0 })
      .then((data) => setSellerOptions((data.sellers || []).map((seller) => seller.seller_name)))
      .catch(() => setSellerOptions(USERS));
  }, [authUser?.seller_name, isAdmin, isLead]);

  return (
    <div className="card card-no-stripe" style={{ paddingTop: 0 }}>
      {/* Sub-tab bar */}
      <div style={{ display: "flex", borderBottom: "1px solid #334155", marginBottom: 20, paddingTop: 4, gap: 4 }}>
        <button style={TAB_STYLE(innerTab === "shop")} onClick={() => setInnerTab("shop")}>Shop</button>
        <button style={TAB_STYLE(innerTab === "account")} onClick={() => setInnerTab("account")}>Account</button>
        {isAdmin && <button style={TAB_STYLE(innerTab === "users")} onClick={() => setInnerTab("users")}>Users</button>}
      </div>

      {innerTab === "shop" && <ShopPanel authUser={authUser} isAdmin={isAdmin} isLead={isLead} sellerOptions={sellerOptions} />}
      {innerTab === "account" && <AccountPanel />}
      {innerTab === "users" && isAdmin && <UserAccountsPanel sellerOptions={sellerOptions} />}
    </div>
  );
}

function ShopPanel({ authUser, isAdmin, isLead, sellerOptions }) {
  const { sortedShops, loadInitialData } = useAppContext();
  const [newShopName, setNewShopName] = useState("");
  const [newShopUser, setNewShopUser] = useState(isAdmin ? "" : (authUser?.seller_name || ""));
  const [newShopStatus, setNewShopStatus] = useState("active");
  const [shopSearch, setShopSearch] = useState("");
  const [editingShopName, setEditingShopName] = useState("");
  const [shopModalOpen, setShopModalOpen] = useState(false);
  const q = shopSearch.trim().toLowerCase();
  const filteredShops = useMemo(
    () => (
      q
        ? sortedShops.filter((shop) => (
          (shop.shop_name || "").toLowerCase().includes(q) ||
          (shop.user_name || "").toLowerCase().includes(q) ||
          (shop.status || "active").toLowerCase().includes(q)
        ))
        : sortedShops
    ),
    [q, sortedShops]
  );
  const table = useTableView(filteredShops, {
    defaultPageSize: 25,
    resetKey: `shops-${q}-${filteredShops.length}`,
  });

  useEffect(() => {
    if (!isAdmin) setNewShopUser(authUser?.seller_name || "");
  }, [authUser?.seller_name, isAdmin]);

  const resetShopForm = () => {
    setEditingShopName("");
    setNewShopName("");
    setNewShopUser(isAdmin ? "" : (authUser?.seller_name || ""));
    setNewShopStatus("active");
  };

  const openCreateShop = () => {
    resetShopForm();
    setShopModalOpen(true);
  };

  const closeShopModal = () => {
    resetShopForm();
    setShopModalOpen(false);
  };

  const handleAdd = async () => {
    if (!newShopName || !newShopUser) return alert("Enter shop name and select seller!");
    try {
      if (editingShopName) {
        if (isAdmin) {
          await apiFetch(`/shops/details?current_shop_name=${encodeURIComponent(editingShopName)}`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ shop_name: newShopName, user_name: newShopUser, status: newShopStatus }),
          });
        } else {
          await apiFetch(`/shops/status?shop_name=${encodeURIComponent(editingShopName)}`, {
            method: "PATCH",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ status: newShopStatus }),
          });
        }
      } else {
        await apiPost("/shops", { shop_name: newShopName, user_name: newShopUser, status: newShopStatus });
      }
      closeShopModal();
      await loadInitialData();
    } catch (e) {
      alert("Error: " + e.message);
    }
  };

  const startEditingShop = (shop) => {
    setEditingShopName(shop.shop_name);
    setNewShopName(shop.shop_name);
    setNewShopUser(shop.user_name);
    setNewShopStatus(shop.status || "active");
    setShopModalOpen(true);
  };

  const handleDelete = async (shopName) => {
    if (!window.confirm(`Delete shop [${shopName}]?`)) return;
    try {
      await apiFetch(`/shops?shop_name=${encodeURIComponent(shopName)}`, { method: "DELETE" });
      await loadInitialData();
    } catch {
      alert("Connection error");
    }
  };

  return (
    <>
      <div className="manage-section-header">
        <div>
          <div className="grid-title manage-section-title">SHOPS</div>
          <div className="manage-section-meta">
            {filteredShops.length.toLocaleString()} / {sortedShops.length.toLocaleString()} shops
          </div>
        </div>
        {!isLead && <button type="button" onClick={openCreateShop} className="btn btn-primary">Create shop</button>}
      </div>
      <input
        type="text"
        placeholder="Search..."
        value={shopSearch}
        onChange={(e) => setShopSearch(e.target.value)}
        className="input manage-search-input"
      />

      {shopModalOpen && !isLead && (
        <ManageFormModal title={editingShopName ? "Edit shop" : "Create shop"} onClose={closeShopModal}>
          <form
            className="manage-modal-form"
            onSubmit={(event) => {
              event.preventDefault();
              handleAdd();
            }}
          >
            <div className="manage-modal-grid">
              <label className="manage-form-field">
                <span>Shop name</span>
                <input
                  type="text"
                  placeholder="Shop name"
                  value={newShopName}
                  onChange={(e) => setNewShopName(e.target.value)}
                  className="input"
                  autoFocus={!editingShopName || isAdmin}
                  disabled={Boolean(editingShopName) && !isAdmin}
                />
              </label>
              <label className="manage-form-field">
                <span>Seller</span>
                {isAdmin ? (
                  <select value={newShopUser} onChange={(e) => setNewShopUser(e.target.value)} className="select">
                    <option value="">Select seller</option>
                    {sellerOptions.map((seller) => <option key={seller} value={seller}>{seller}</option>)}
                  </select>
                ) : (
                  <input className="input" value={newShopUser} disabled aria-label="Assigned seller" />
                )}
              </label>
              <label className="manage-form-field manage-form-field-wide">
                <span>Status</span>
                <select value={newShopStatus} onChange={(e) => setNewShopStatus(e.target.value)} className="select">
                  <option value="active">Active</option>
                  <option value="pending">Pending</option>
                  <option value="die">Die</option>
                </select>
              </label>
            </div>
            <div className="manage-modal-actions">
              <button type="button" className="btn-danger" onClick={closeShopModal}>Cancel</button>
              <button type="submit" className="btn btn-primary">
                {editingShopName ? "Save changes" : "Create shop"}
              </button>
            </div>
          </form>
        </ManageFormModal>
      )}

      <div className="table-container">
        <div className="report-table-scroll">
          <table>
          <thead>
            <tr style={{ background: "#334155" }}>
              <th className="th" style={{ color: "#fff" }}>Shop</th>
              <th className="th" style={{ color: "#fff" }}>Seller</th>
              <th className="th" style={{ color: "#fff", textAlign: "center" }}>Status</th>
              <th className="th" style={{ color: "#fff" }}>Last updated</th>
              {!isLead && <th className="th" style={{ color: "#fff", textAlign: "center" }}>Action</th>}
            </tr>
          </thead>
          <tbody>
            {table.pageRows.map((s, i) => {
              const st = s.status || "active";
              return (
                <tr key={i} className="tr-hover">
                  <td className="td">{s.shop_name}</td>
                  <td className="td font-bold text-primary">{s.user_name}</td>
                  <td className="td" style={{ textAlign: "center" }}>
                    <StatusBadge status={st} />
                  </td>
                  <td className="td">{formatUpdatedAt(s.updated_at)}</td>
                  {!isLead && (
                    <td className="td text-center">
                      <div style={{ display: "flex", justifyContent: "center", gap: 8, flexWrap: "wrap" }}>
                        <button onClick={() => startEditingShop(s)} className="btn btn-primary">Edit</button>
                        <button onClick={() => handleDelete(s.shop_name)} className="btn-danger">Delete</button>
                      </div>
                    </td>
                  )}
                </tr>
              );
            })}
            {table.totalRows === 0 && (
              <tr>
                <td className="td" colSpan={isLead ? 4 : 5} style={{ color: "#64748b", textAlign: "center" }}>
                  {sortedShops.length === 0 ? "Chưa có shop nào" : "Không tìm thấy"}
                </td>
              </tr>
            )}
          </tbody>
        </table>
        </div>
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

function AccountPanel() {
  const { authUser, sortedShops } = useAppContext();
  const isAdmin = authUser?.role === "admin";
  const isLead = authUser?.role === "lead";
  const [accounts, setAccounts] = useState([]);
  const [search, setSearch] = useState("");
  const [editingAccount, setEditingAccount] = useState(null);
  const [accountForm, setAccountForm] = useState({ creator_name: "", shop_name: "", status: "active" });

  const load = useCallback(() => {
    apiFetch("/creators/status").then((d) => setAccounts(d || [])).catch(() => {});
  }, []);
  useEffect(() => { load(); }, [load]);

  const startEditingAccount = (account) => {
    setEditingAccount({ creator_name: account.creator_name, shop_name: account.shop_name });
    setAccountForm({
      creator_name: account.creator_name,
      shop_name: account.shop_name,
      status: account.status || "active",
    });
  };

  const closeAccountModal = () => {
    setEditingAccount(null);
    setAccountForm({ creator_name: "", shop_name: "", status: "active" });
  };

  const saveAccount = async () => {
    if (!editingAccount || !accountForm.creator_name.trim() || !accountForm.shop_name) return;
    try {
      if (isAdmin) {
        const query = new URLSearchParams({
          current_creator_name: editingAccount.creator_name,
          current_shop_name: editingAccount.shop_name,
        });
        await apiFetch(`/creators/details?${query.toString()}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(accountForm),
        });
      } else {
        const query = new URLSearchParams({
          creator_name: editingAccount.creator_name,
          shop_name: editingAccount.shop_name,
        });
        await apiFetch(`/creators/status?${query.toString()}`, {
          method: "PATCH",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ status: accountForm.status }),
        });
      }
      closeAccountModal();
      await load();
    } catch (error) {
      alert(error.message || "Unable to update channel");
    }
  };

  const q = search.trim().toLowerCase();
  const filtered = q
    ? accounts.filter(
        (c) =>
          (c.creator_name || "").toLowerCase().includes(q) ||
          (c.shop_name || "").toLowerCase().includes(q) ||
          (c.user_name || "").toLowerCase().includes(q)
      )
    : accounts;
  const dieCount = accounts.filter((c) => c.status === "die").length;
  const table = useTableView(filtered, {
    defaultPageSize: 25,
    resetKey: `accounts-${q}-${filtered.length}`,
  });

  return (
    <>
      <div className="manage-section-header">
        <div>
          <div className="grid-title manage-section-title">CHANNEL ACCOUNTS</div>
          <div className="manage-section-meta">
            {filtered.length.toLocaleString()} / {accounts.length.toLocaleString()} channels
            {dieCount > 0 && <span className="manage-section-danger">· {dieCount} die (không alert)</span>}
          </div>
        </div>
      </div>
      <input
        type="text"
        placeholder="Search..."
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        className="input manage-search-input"
      />

      {editingAccount && !isLead && (
        <ManageFormModal title="Edit account" onClose={closeAccountModal}>
          <form
            className="manage-modal-form"
            onSubmit={(event) => {
              event.preventDefault();
              saveAccount();
            }}
          >
            <div className="manage-modal-grid">
              <label className="manage-form-field">
                <span>Channel name</span>
                <input
                  className="input"
                  value={accountForm.creator_name}
                  onChange={(event) => setAccountForm((previous) => ({ ...previous, creator_name: event.target.value }))}
                  placeholder="Channel name"
                  autoFocus={isAdmin}
                  disabled={!isAdmin}
                  required
                />
              </label>
              <label className="manage-form-field">
                <span>Shop</span>
                <select
                  className="select"
                  value={accountForm.shop_name}
                  onChange={(event) => setAccountForm((previous) => ({ ...previous, shop_name: event.target.value }))}
                  disabled={!isAdmin}
                  required
                >
                  {sortedShops.map((shop) => (
                    <option key={shop.shop_name} value={shop.shop_name}>{shop.shop_name} ({shop.user_name})</option>
                  ))}
                </select>
              </label>
              <label className="manage-form-field manage-form-field-wide">
                <span>Status</span>
                <select
                  className="select"
                  value={accountForm.status}
                  onChange={(event) => setAccountForm((previous) => ({ ...previous, status: event.target.value }))}
                  autoFocus={!isAdmin}
                >
                  <option value="active">Active</option>
                  <option value="die">Die</option>
                </select>
              </label>
            </div>
            <div className="manage-modal-actions">
              <button type="button" className="btn-danger" onClick={closeAccountModal}>Cancel</button>
              <button type="submit" className="btn btn-primary">Save changes</button>
            </div>
          </form>
        </ManageFormModal>
      )}
      <div className="table-container">
        <div className="report-table-scroll">
          <table>
          <thead>
            <tr style={{ background: "#334155" }}>
              <th className="th" style={{ color: "#fff" }}>Channel</th>
              <th className="th" style={{ color: "#fff" }}>Shop</th>
              <th className="th" style={{ color: "#fff" }}>Seller</th>
              <th className="th" style={{ color: "#fff", textAlign: "center" }}>Status</th>
              <th className="th" style={{ color: "#fff" }}>Last updated</th>
              {!isLead && <th className="th" style={{ color: "#fff", textAlign: "center" }}>Action</th>}
            </tr>
          </thead>
          <tbody>
            {table.pageRows.map((c) => {
              const st = c.status || "active";
              return (
                <tr key={`${c.user_name || ""}::${c.shop_name || ""}::${c.creator_name}`} className="tr-hover">
                  <td className="td" style={{ color: st === "die" ? "#ef4444" : undefined }}>
                    {c.creator_name}{st === "die" ? " 💀" : ""}
                  </td>
                  <td className="td" style={{ color: "#94a3b8" }}>{c.shop_name || "—"}</td>
                  <td className="td" style={{ color: "var(--color-primary)", fontWeight: 700 }}>{c.user_name || "—"}</td>
                  <td className="td" style={{ textAlign: "center" }}>
                    <StatusBadge status={st} />
                  </td>
                  <td className="td">{formatUpdatedAt(c.updated_at)}</td>
                  {!isLead && (
                    <td className="td text-center">
                      <button className="btn btn-primary" onClick={() => startEditingAccount(c)}>Edit</button>
                    </td>
                  )}
                </tr>
              );
            })}
            {table.totalRows === 0 && (
              <tr>
                <td className="td" colSpan={isLead ? 5 : 6} style={{ color: "#64748b", textAlign: "center" }}>
                  {accounts.length === 0 ? "Chưa có account nào" : "Không tìm thấy"}
                </td>
              </tr>
            )}
          </tbody>
        </table>
        </div>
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

function UserAccountsPanel({ sellerOptions }) {
  const [users, setUsers] = useState([]);
  const [editingId, setEditingId] = useState(null);
  const [approvalTarget, setApprovalTarget] = useState(null);
  const [approvalSeller, setApprovalSeller] = useState("");
  const [approvalError, setApprovalError] = useState("");
  const [approving, setApproving] = useState(false);
  const [teamMemberIds, setTeamMemberIds] = useState([]);
  const [teamLoading, setTeamLoading] = useState(false);
  const [teamLoadError, setTeamLoadError] = useState("");
  const [teamPickerOpen, setTeamPickerOpen] = useState(false);
  const [teamMemberSearch, setTeamMemberSearch] = useState("");
  const [form, setForm] = useState(EMPTY_USER_FORM);
  const [search, setSearch] = useState("");
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [loading, setLoading] = useState(false);

  const loadUsers = useCallback(async () => {
    try {
      const data = await apiFetch("/auth/users", { cacheTtlMs: 0 });
      setUsers(data.users || []);
    } catch (e) {
      setError(e.message || "Unable to load users");
    }
  }, []);

  useEffect(() => {
    loadUsers();
  }, [loadUsers]);

  const closeUserModal = () => {
    setEditingId(null);
    setForm(EMPTY_USER_FORM);
    setTeamMemberIds([]);
    setTeamLoading(false);
    setTeamLoadError("");
    setTeamPickerOpen(false);
    setTeamMemberSearch("");
    setError("");
  };

  const loadLeadMembers = useCallback(async (leadUserId) => {
    setTeamLoading(true);
    setTeamLoadError("");
    try {
      const data = await apiFetch(`/auth/users/${leadUserId}/team-members`, { cacheTtlMs: 0 });
      setTeamMemberIds((data.members || []).map((member) => String(member.id)));
    } catch (requestError) {
      const message = requestError.message || "Unable to load this Lead's team members";
      setTeamLoadError(message);
      setError(message);
    } finally {
      setTeamLoading(false);
    }
  }, []);

  const editUser = (user) => {
    setApprovalTarget(null);
    setEditingId(user.id);
    setForm({
      full_name: user.full_name || "",
      username: user.username || "",
      email: user.email || "",
      role: user.role || "user",
      seller_name: user.seller_name || "",
      approval_status: user.approval_status || "approved",
      password: "",
    });
    setTeamMemberIds([]);
    setTeamLoadError("");
    setTeamPickerOpen(false);
    setTeamMemberSearch("");
    setError("");
    setMessage("");
    if (user.role === "lead") void loadLeadMembers(user.id);
  };

  const createUser = () => {
    setApprovalTarget(null);
    setEditingId("new");
    setForm({ ...EMPTY_USER_FORM, approval_status: "approved" });
    setTeamMemberIds([]);
    setTeamLoading(false);
    setTeamLoadError("");
    setTeamPickerOpen(false);
    setTeamMemberSearch("");
    setError("");
    setMessage("");
  };

  const updateField = (key, value) => {
    if (key === "role") {
      setTeamLoadError("");
      if (value !== "lead") {
        setTeamMemberIds([]);
        setTeamPickerOpen(false);
        setTeamMemberSearch("");
      }
    }
    setForm((prev) => ({
      ...prev,
      [key]: value,
      ...(key === "role" && value === "lead" ? { seller_name: "" } : {}),
    }));
  };

  const saveUser = async (event) => {
    event.preventDefault();
    if (!editingId) return;
    setError("");
    setMessage("");

    const payload = {
      full_name: form.full_name.trim(),
      username: form.username.trim(),
      email: form.email.trim(),
      role: form.role,
      seller_name: form.seller_name.trim(),
      approval_status: form.approval_status,
    };
    if (payload.role === "lead") {
      payload.member_user_ids = teamMemberIds.map((memberId) => Number(memberId));
    }
    if (!payload.full_name || !payload.username || !payload.email) {
      setError("Full name, username, and email are required");
      return;
    }
    if (form.password.trim()) {
      if (form.password.trim().length < 6) {
        setError("Password must be at least 6 characters");
        return;
      }
      payload.password = form.password.trim();
    }
    if (editingId === "new" && !payload.password) {
      setError("A password is required for a new user");
      return;
    }

    setLoading(true);
    try {
      const isCreating = editingId === "new";
      const data = await apiFetch(isCreating ? "/auth/users" : `/auth/users/${editingId}`, {
        method: isCreating ? "POST" : "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      if (data.token) {
        const updatedAuthUser = {
          username: data.username,
          full_name: data.full_name,
          email: data.email,
          role: data.role,
          seller_name: data.seller_name || "",
          approval_status: data.approval_status || "approved",
        };
        localStorage.setItem("auth_token", data.token);
        localStorage.setItem("auth_user", JSON.stringify(updatedAuthUser));
      }
      await loadUsers();
      closeUserModal();
      setMessage(isCreating ? "User created" : "User updated");
    } catch (e) {
      setError(e.message || "Unable to update user");
    } finally {
      setLoading(false);
    }
  };

  const openApprovalModal = (user) => {
    setEditingId(null);
    setApprovalTarget(user);
    setApprovalSeller("");
    setApprovalError("");
    setError("");
    setMessage("");
  };

  const closeApprovalModal = () => {
    if (approving) return;
    setApprovalTarget(null);
    setApprovalSeller("");
    setApprovalError("");
  };

  const approveUser = async (event) => {
    event.preventDefault();
    if (!approvalTarget) return;

    const sellerName = approvalSeller.trim();
    if (approvalTarget.role === "user" && !sellerName) {
      setApprovalError("Enter a new seller name before approving this account");
      return;
    }

    setApproving(true);
    setApprovalError("");
    try {
      await apiFetch(`/auth/users/${approvalTarget.id}/approval`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          approval_status: "approved",
          seller_name: approvalTarget.role === "user" ? sellerName : null,
        }),
      });
      await loadUsers();
      setApprovalTarget(null);
      setApprovalSeller("");
      setMessage("Account approved");
    } catch (e) {
      setApprovalError(e.message || "Unable to approve account");
    } finally {
      setApproving(false);
    }
  };

  const deleteUser = async (user) => {
    if (!window.confirm(`Delete user ${user.username}?`)) return;
    try {
      await apiFetch(`/auth/users/${user.id}`, { method: "DELETE" });
      await loadUsers();
      if (editingId === user.id) closeUserModal();
    } catch (e) {
      setError(e.message || "Unable to delete user");
    }
  };

  const q = search.trim().toLowerCase();
  const filtered = q
    ? users.filter((user) =>
        (user.full_name || "").toLowerCase().includes(q) ||
        (user.username || "").toLowerCase().includes(q) ||
        (user.email || "").toLowerCase().includes(q) ||
        (user.seller_name || "").toLowerCase().includes(q)
      )
    : users;
  const pendingCount = users.filter((user) => user.approval_status === "pending").length;
  const eligibleTeamMembers = users.filter((user) => (
    user.role === "user"
    && user.approval_status === "approved"
    && user.seller_name
    && String(user.id) !== String(editingId)
  ));
  const selectedTeamMemberCount = teamMemberIds.length;
  const normalizedTeamMemberSearch = teamMemberSearch.trim().toLowerCase();
  const visibleTeamMembers = normalizedTeamMemberSearch
    ? eligibleTeamMembers.filter((member) => [
        member.full_name,
        member.username,
        member.seller_name,
      ].some((value) => String(value || "").toLowerCase().includes(normalizedTeamMemberSearch)))
    : eligibleTeamMembers;
  const toggleTeamMember = (memberId) => {
    setTeamMemberIds((current) => (
      current.includes(memberId)
        ? current.filter((id) => id !== memberId)
        : [...current, memberId]
    ));
  };
  const toggleTeamMemberPicker = () => {
    if (teamPickerOpen) setTeamMemberSearch("");
    setTeamPickerOpen((open) => !open);
  };

  return (
    <>
      <div className="manage-section-header">
        <div>
          <div className="grid-title manage-section-title">USER ACCOUNTS</div>
          <div className="manage-section-meta">{pendingCount} awaiting approval</div>
        </div>
        <button type="button" className="btn btn-primary" onClick={createUser}>Add user manually</button>
      </div>

      {message && <div className="manage-section-status success">{message}</div>}
      {!editingId && error && <div className="manage-section-status error">{error}</div>}

      <input
        type="text"
        placeholder="Search..."
        value={search}
        onChange={(e) => setSearch(e.target.value)}
        className="input manage-search-input"
      />

      {editingId && (
        <ManageFormModal title={editingId === "new" ? "Create user manually" : "Edit user"} onClose={closeUserModal}>
          <form onSubmit={saveUser} className="manage-modal-form">
            <div className="manage-modal-grid">
              <label className="manage-form-field">
                <span>Full name</span>
                <input
                  className="input"
                  placeholder="Full name"
                  value={form.full_name}
                  onChange={(e) => updateField("full_name", e.target.value)}
                  autoFocus
                  required
                />
              </label>
              <label className="manage-form-field">
                <span>Username</span>
                <input
                  className="input"
                  placeholder="Username"
                  value={form.username}
                  onChange={(e) => updateField("username", e.target.value)}
                  required
                />
              </label>
              <label className="manage-form-field manage-form-field-wide">
                <span>Email</span>
                <input
                  className="input"
                  type="email"
                  placeholder="Email"
                  value={form.email}
                  onChange={(e) => updateField("email", e.target.value)}
                  required
                />
              </label>
              <label className="manage-form-field">
                <span>Role</span>
                <select className="select" value={form.role} onChange={(e) => updateField("role", e.target.value)}>
                  <option value="user">user</option>
                  <option value="lead">lead</option>
                  <option value="admin">admin</option>
                </select>
              </label>
              <label className="manage-form-field">
                <span>Seller</span>
                <input
                  className="input"
                  list="seller-name-options"
                  placeholder="Seller name"
                  value={form.seller_name}
                  onChange={(e) => updateField("seller_name", e.target.value)}
                  disabled={form.role === "lead"}
                />
                <datalist id="seller-name-options">
                  {sellerOptions.map((seller) => <option key={seller} value={seller} />)}
                </datalist>
              </label>
              {form.role === "lead" && (
                <label className="manage-form-field manage-form-field-wide">
                  <span>Team members</span>
                  <div className="manage-member-picker">
                    <button
                      type="button"
                      className="input manage-team-member-trigger"
                      onClick={toggleTeamMemberPicker}
                      disabled={teamLoading}
                      aria-expanded={teamPickerOpen}
                      aria-controls="lead-team-member-picker"
                    >
                      <span>{teamLoading ? "Loading members..." : `Select members (${selectedTeamMemberCount})`}</span>
                      <span className="manage-team-member-caret" aria-hidden="true" />
                    </button>
                    {teamPickerOpen && (
                      <div id="lead-team-member-picker" className="manage-team-member-panel">
                        <div className="manage-team-member-panel-header">
                          <input
                            className="input manage-team-member-search"
                            type="search"
                            placeholder="Search member name..."
                            value={teamMemberSearch}
                            onChange={(event) => setTeamMemberSearch(event.target.value)}
                            autoFocus
                          />
                        </div>
                        <div className="manage-team-member-list">
                          {visibleTeamMembers.map((member) => {
                            const memberId = String(member.id);
                            return (
                              <label key={member.id} className="manage-team-member-option">
                                <input
                                  type="checkbox"
                                  checked={teamMemberIds.includes(memberId)}
                                  onChange={() => toggleTeamMember(memberId)}
                                />
                                <span>
                                  <strong>{member.full_name || member.username}</strong> (@{member.username}) - {member.seller_name}
                                </span>
                              </label>
                            );
                          })}
                          {visibleTeamMembers.length === 0 && (
                            <div className="manage-team-member-empty">
                              {eligibleTeamMembers.length === 0 ? "There are no approved seller users available." : "No members match your search."}
                            </div>
                          )}
                        </div>
                        <div className="manage-team-member-panel-footer">
                          <button type="button" className="manage-team-member-done" onClick={toggleTeamMemberPicker}>
                            Done
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                  <small className="manage-field-hint">
                    Admin selects the approved users whose metrics this Lead can view.
                  </small>
                  <select
                    hidden
                    className="select manage-team-member-select"
                    multiple
                    size={Math.min(Math.max(eligibleTeamMembers.length, 3), 6)}
                    value={teamMemberIds}
                    onChange={(event) => {
                      setTeamMemberIds(Array.from(event.target.selectedOptions, (option) => option.value));
                    }}
                    disabled={teamLoading}
                    aria-label="Select members for this Lead"
                  >
                    {eligibleTeamMembers.map((member) => (
                      <option key={member.id} value={member.id}>
                        {member.full_name || member.username} (@{member.username}) — {member.seller_name}
                      </option>
                    ))}
                  </select>
                  <small className="manage-field-hint">
                    Admin selects the approved users whose metrics this Lead can view. Hold Ctrl or ⌘ to select more than one.
                  </small>
                  {!teamLoading && eligibleTeamMembers.length === 0 && (
                    <small className="manage-field-hint">There are no approved seller users available.</small>
                  )}
                </label>
              )}
              <label className="manage-form-field">
                <span>Approval</span>
                <select className="select" value={form.approval_status} onChange={(e) => updateField("approval_status", e.target.value)}>
                  <option value="approved">approved</option>
                  <option value="pending">pending</option>
                </select>
              </label>
              <label className="manage-form-field">
                <span>{editingId === "new" ? "Password" : "New password"}</span>
                <input
                  className="input"
                  type="password"
                  placeholder={editingId === "new" ? "Password" : "Leave blank to keep current password"}
                  value={form.password}
                  onChange={(e) => updateField("password", e.target.value)}
                  required={editingId === "new"}
                />
              </label>
            </div>
            {error && <div className="manage-section-status error">{error}</div>}
            <div className="manage-modal-actions">
              <button type="button" className="btn-danger" onClick={closeUserModal}>Cancel</button>
              <button className="btn btn-primary" type="submit" disabled={loading || teamLoading || Boolean(teamLoadError)}>
                {loading ? "Saving..." : (editingId === "new" ? "Create user" : "Save changes")}
              </button>
            </div>
          </form>
        </ManageFormModal>
      )}
      {approvalTarget && (
        <ManageFormModal title="Approve account" onClose={closeApprovalModal}>
          <form onSubmit={approveUser} className="manage-modal-form">
            <div className="manage-approval-user">
              <strong>{approvalTarget.full_name}</strong>
              <span>@{approvalTarget.username}</span>
              <span>{approvalTarget.email}</span>
            </div>

            {approvalTarget.role === "user" && (
              <label className="manage-form-field">
                <span>New seller name</span>
                <input
                  className="input"
                  type="text"
                  placeholder="Enter seller name"
                  value={approvalSeller}
                  onChange={(event) => {
                    setApprovalSeller(event.target.value);
                    setApprovalError("");
                  }}
                  maxLength={100}
                  autoComplete="off"
                  autoFocus
                  required
                />
              </label>
            )}

            {approvalError && <div className="manage-section-status error">{approvalError}</div>}
            <div className="manage-modal-actions">
              <button type="button" className="btn-danger" onClick={closeApprovalModal} disabled={approving}>Cancel</button>
              <button className="btn btn-primary" type="submit" disabled={approving}>
                {approving ? "Approving..." : "Approve account"}
              </button>
            </div>
          </form>
        </ManageFormModal>
      )}
      <div className="table-container">
        <div className="report-table-scroll">
          <table>
            <thead>
              <tr style={{ background: "#334155" }}>
                <th className="th" style={{ color: "#fff" }}>User</th>
                <th className="th" style={{ color: "#fff" }}>Email</th>
                <th className="th" style={{ color: "#fff" }}>Role</th>
                <th className="th" style={{ color: "#fff" }}>Seller</th>
                <th className="th" style={{ color: "#fff" }}>Approval</th>
                <th className="th" style={{ color: "#fff" }}>Last updated</th>
                <th className="th" style={{ color: "#fff", textAlign: "center" }}>Action</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((user) => (
                <tr key={user.id} className="tr-hover">
                  <td className="td">
                    <div style={{ fontWeight: 800, color: "var(--text-primary)" }}>{user.full_name}</div>
                    <div style={{ color: "#60a5fa", fontSize: 12 }}>@{user.username}</div>
                  </td>
                  <td className="td" style={{ color: user.email ? undefined : "#fb923c" }}>{user.email || "No email"}</td>
                  <td className="td">{user.role}</td>
                  <td className="td">{user.seller_name || "Unassigned"}</td>
                  <td className="td" style={{ color: user.approval_status === "pending" ? "#fb923c" : "#22c55e", fontWeight: 800 }}>
                    {user.approval_status}
                  </td>
                  <td className="td">{formatUpdatedAt(user.updated_at || user.created_at)}</td>
                  <td className="td text-center">
                    <div style={{ display: "flex", justifyContent: "center", gap: 8, flexWrap: "wrap" }}>
                      {user.approval_status === "pending" && (
                        <button className="btn btn-primary" onClick={() => openApprovalModal(user)}>Approve</button>
                      )}
                      <button className="btn btn-primary" onClick={() => editUser(user)}>Edit</button>
                      {!user.is_current && <button className="btn-danger" onClick={() => deleteUser(user)}>Delete</button>}
                    </div>
                  </td>
                </tr>
              ))}
              {filtered.length === 0 && (
                <tr>
                  <td className="td" colSpan={7} style={{ color: "#64748b", textAlign: "center" }}>
                    No users found
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    </>
  );
}
