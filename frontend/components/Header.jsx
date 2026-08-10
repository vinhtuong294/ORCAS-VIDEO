import React, { useState, useEffect, useRef } from "react";
import { createPortal } from "react-dom";
import { useAppContext } from "../context/AppContext";
import { apiFetch } from "../hooks/useApi";
import { getVisibleTabs } from "../utils/constants";

function TabIcon({ name }) {
  const common = {
    width: 18,
    height: 18,
    viewBox: "0 0 24 24",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 2,
    strokeLinecap: "round",
    strokeLinejoin: "round",
    "aria-hidden": true,
  };

  const icons = {
    dashboard: (
      <svg {...common}>
        <rect x="3" y="3" width="7" height="7" rx="2" />
        <rect x="14" y="3" width="7" height="7" rx="2" />
        <rect x="3" y="14" width="7" height="7" rx="2" />
        <rect x="14" y="14" width="7" height="7" rx="2" />
      </svg>
    ),
    alerts: (
      <svg {...common}>
        <path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9" />
        <path d="M10 21h4" />
      </svg>
    ),
    trending: (
      <svg {...common}>
        <path d="M4 18 10 12l4 4 6-9" />
        <path d="M15 7h5v5" />
        <circle cx="6" cy="18" r="2" />
      </svg>
    ),
    predict: (
      <svg {...common}>
        <path d="M4 18 10 12l4 4 6-9" />
        <path d="M15 7h5v5" />
      </svg>
    ),
    database: (
      <svg {...common}>
        <ellipse cx="12" cy="5" rx="8" ry="3" />
        <path d="M4 5v6c0 1.7 3.6 3 8 3s8-1.3 8-3V5" />
        <path d="M4 11v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6" />
      </svg>
    ),
    report: (
      <svg {...common}>
        <path d="M7 3h7l4 4v14H7z" />
        <path d="M14 3v5h5" />
        <path d="M9 14h6" />
        <path d="M9 18h4" />
      </svg>
    ),
    videos: (
      <svg {...common}>
        <rect x="3" y="5" width="14" height="14" rx="2" />
        <path d="m17 9 4-2v10l-4-2" />
      </svg>
    ),
    orders: (
      <svg {...common}>
        <path d="M6 6h15l-2 8H8z" />
        <path d="M6 6 5 3H2" />
        <circle cx="9" cy="20" r="1" />
        <circle cx="18" cy="20" r="1" />
      </svg>
    ),
    shops: (
      <svg {...common}>
        <path d="M4 10h16l-1-5H5z" />
        <path d="M5 10v10h14V10" />
        <path d="M9 20v-6h6v6" />
      </svg>
    ),
  };

  return icons[name] || icons.dashboard;
}

function ThemeIcon({ lightMode }) {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {lightMode ? (
        <path d="M20 14.5A8 8 0 0 1 9.5 4a7 7 0 1 0 10.5 10.5Z" />
      ) : (
        <>
          <circle cx="12" cy="12" r="4" />
          <path d="M12 2v2" />
          <path d="M12 20v2" />
          <path d="m4.93 4.93 1.41 1.41" />
          <path d="m17.66 17.66 1.41 1.41" />
          <path d="M2 12h2" />
          <path d="M20 12h2" />
          <path d="m6.34 17.66-1.41 1.41" />
          <path d="m19.07 4.93-1.41 1.41" />
        </>
      )}
    </svg>
  );
}

function MoreIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
      <circle cx="5" cy="12" r="2" />
      <circle cx="12" cy="12" r="2" />
      <circle cx="19" cy="12" r="2" />
    </svg>
  );
}

function formatTabLabel(label) {
  return label.charAt(0) + label.slice(1).toLowerCase();
}

const PRIMARY_MOBILE_TABS = ["dashboard", "trending", "alerts", "predict"];

export default function Header({ authUser, onLogout, onAuthUserChange }) {
  const { activeTab, setActiveTab } = useAppContext();
  const [lightMode, setLightMode] = useState(() => localStorage.getItem("theme") === "light");
  const [mobileMoreOpen, setMobileMoreOpen] = useState(false);
  const [accountMenuOpen, setAccountMenuOpen] = useState(false);
  const [accountModalOpen, setAccountModalOpen] = useState(false);
  const accountMenuRef = useRef(null);
  const visibleTabs = getVisibleTabs(authUser);
  const active = visibleTabs.find((tab) => tab.key === activeTab) || visibleTabs[0];
  const primaryMobileTabs = visibleTabs.filter((tab) => PRIMARY_MOBILE_TABS.includes(tab.key));
  const overflowMobileTabs = visibleTabs.filter((tab) => !PRIMARY_MOBILE_TABS.includes(tab.key));
  const isMoreActive = overflowMobileTabs.some((tab) => tab.key === activeTab);

  const selectTab = (key) => {
    setActiveTab(key);
    setMobileMoreOpen(false);
  };

  useEffect(() => {
    document.body.classList.toggle("light-mode", lightMode);
    localStorage.setItem("theme", lightMode ? "light" : "dark");
  }, [lightMode]);

  useEffect(() => {
    if (!visibleTabs.some((tab) => tab.key === activeTab)) {
      setActiveTab("dashboard");
    }
  }, [activeTab, setActiveTab, visibleTabs]);

  useEffect(() => {
    if (!accountMenuOpen) return undefined;

    const closeAccountMenu = (event) => {
      if (!accountMenuRef.current?.contains(event.target)) {
        setAccountMenuOpen(false);
      }
    };
    const handleKeyDown = (event) => {
      if (event.key === "Escape") setAccountMenuOpen(false);
    };

    document.addEventListener("pointerdown", closeAccountMenu);
    window.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("pointerdown", closeAccountMenu);
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [accountMenuOpen]);

  return (
    <>
      <aside className={`sidebar ${accountMenuOpen ? "account-menu-open" : ""}`}>
        <div className="sidebar-brand">
          <div className="logo-glow">
            <img src="/ORCAS_WHITE.png" alt="ORCAS" className="sidebar-logo" />
          </div>
          <div>
            <h1 className="sidebar-title">ORCAS</h1>
            <p className="sidebar-subtitle">Analytics</p>
          </div>
        </div>

        <nav className="sidebar-nav">
          {visibleTabs.map((tab) => (
            <button
              key={tab.key}
              onClick={() => selectTab(tab.key)}
              className={`sidebar-tab ${activeTab === tab.key ? "active" : ""}`}
            >
              <span className="sidebar-tab-icon"><TabIcon name={tab.key} /></span>
              <span className="sidebar-tab-label">{tab.label}</span>
              {activeTab === tab.key && <span className="sidebar-tab-active-bar" />}
            </button>
          ))}
        </nav>

        <div className="sidebar-footer">
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", marginBottom: 6 }}>
            <div className="sidebar-footer-text">TikTok Video Push</div>
            <button
              className="theme-toggle"
              onClick={() => setLightMode((v) => !v)}
              title={lightMode ? "Switch to Dark Mode" : "Switch to Light Mode"}
            >
              <ThemeIcon lightMode={lightMode} />
            </button>
          </div>
          {authUser && (
            <div className="sidebar-account-row" ref={accountMenuRef}>
              <button
                type="button"
                className="sidebar-account-button"
                onClick={() => setAccountMenuOpen((open) => !open)}
                title="Open account menu"
                aria-haspopup="menu"
                aria-expanded={accountMenuOpen}
              >
                <div className="sidebar-footer-sub" style={{ fontWeight: 700, color: "var(--text-accent)", overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>
                  {authUser.full_name}
                </div>
                <div className="sidebar-footer-sub" style={{ fontSize: 10 }}>@{authUser.username}</div>
              </button>
              {accountMenuOpen && (
                <div className="sidebar-account-menu" role="menu">
                  <div className="sidebar-account-menu-summary">
                    <div className="sidebar-account-menu-name">{authUser.full_name || authUser.username}</div>
                    <div className="sidebar-account-menu-email">{authUser.email || `@${authUser.username}`}</div>
                  </div>
                  <button
                    type="button"
                    className="sidebar-account-menu-item"
                    role="menuitem"
                    onClick={() => {
                      setAccountMenuOpen(false);
                      setAccountModalOpen(true);
                    }}
                  >
                    Change password
                  </button>
                  <button
                    type="button"
                    className="sidebar-account-menu-item"
                    role="menuitem"
                    onClick={() => {
                      setAccountMenuOpen(false);
                      onLogout();
                    }}
                  >
                    Sign out
                  </button>
                </div>
              )}
            </div>
          )}
          {!authUser && <div className="sidebar-footer-sub">ORCAS Team</div>}
        </div>
      </aside>

      <header className="mobile-topbar">
        <div className="mobile-brand">
          <img src="/ORCAS_WHITE.png" alt="ORCAS" className="mobile-logo" />
          <div className="mobile-brand-copy">
            <div className="mobile-title">ORCAS</div>
            <div className="mobile-subtitle">{formatTabLabel(active.label)}</div>
          </div>
        </div>
        <div className="mobile-actions">
          <button
            className="mobile-icon-button"
            onClick={() => setLightMode((v) => !v)}
            title={lightMode ? "Switch to Dark Mode" : "Switch to Light Mode"}
          >
            <ThemeIcon lightMode={lightMode} />
          </button>
          {authUser && (
            <button className="app-logout-button mobile-logout-button" onClick={onLogout} title="Log out">
              Out
            </button>
          )}
        </div>
      </header>

      <nav className="mobile-bottom-nav" aria-label="Primary navigation">
        <div className="mobile-bottom-nav-scroll">
          {primaryMobileTabs.map((tab) => (
            <button
              key={tab.key}
              onClick={() => selectTab(tab.key)}
              className={`mobile-nav-tab ${activeTab === tab.key ? "active" : ""}`}
            >
              <span className="mobile-nav-icon"><TabIcon name={tab.key} /></span>
              <span>{formatTabLabel(tab.label)}</span>
            </button>
          ))}
          <button
            type="button"
            onClick={() => setMobileMoreOpen((open) => !open)}
            className={`mobile-nav-tab ${isMoreActive || mobileMoreOpen ? "active" : ""}`}
            aria-expanded={mobileMoreOpen}
          >
            <span className="mobile-nav-icon"><MoreIcon /></span>
            <span>More</span>
          </button>
        </div>
      </nav>

      {mobileMoreOpen && (
        <div className="mobile-more-menu">
          {overflowMobileTabs.map((tab) => (
            <button
              key={tab.key}
              type="button"
              onClick={() => selectTab(tab.key)}
              className={`mobile-more-tab ${activeTab === tab.key ? "active" : ""}`}
            >
              <span className="mobile-nav-icon"><TabIcon name={tab.key} /></span>
              <span>{formatTabLabel(tab.label)}</span>
            </button>
          ))}
        </div>
      )}

      {authUser && accountModalOpen && (
        <AccountSettingsModal
          authUser={authUser}
          onClose={() => setAccountModalOpen(false)}
          onAuthUserChange={onAuthUserChange}
        />
      )}
    </>
  );
}

const ACCOUNT_ERROR_TRANSLATIONS = {
  "Họ tên, username và email là bắt buộc": "Full name, username, and email are required.",
  "Họ tên phải từ 100 ký tự trở xuống": "Full name must be 100 characters or fewer.",
  "Username phải từ 50 ký tự trở xuống": "Username must be 50 characters or fewer.",
  "Email không hợp lệ": "Enter a valid email address.",
  "Vui lòng nhập mật khẩu hiện tại và mật khẩu mới": "Enter your current and new passwords.",
  "Mật khẩu mới cần ít nhất 6 ký tự": "The new password must be at least 6 characters.",
  "Mật khẩu hiện tại không đúng": "The current password is incorrect.",
};

function getAccountErrorMessage(error, fallback) {
  const message = error?.message;
  return ACCOUNT_ERROR_TRANSLATIONS[message] || message || fallback;
}

function AccountSettingsModal({ authUser, onClose, onAuthUserChange }) {
  const [profileForm, setProfileForm] = useState({
    full_name: authUser.full_name || "",
    username: authUser.username || "",
    email: authUser.email || "",
  });
  const [passwordForm, setPasswordForm] = useState({
    current_password: "",
    new_password: "",
    confirm_password: "",
  });
  const [profileStatus, setProfileStatus] = useState({ type: "", text: "" });
  const [passwordStatus, setPasswordStatus] = useState({ type: "", text: "" });
  const [savingProfile, setSavingProfile] = useState(false);
  const [savingPassword, setSavingPassword] = useState(false);

  useEffect(() => {
    const handleKeyDown = (event) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [onClose]);

  const updateProfileField = (key, value) => {
    setProfileForm((prev) => ({ ...prev, [key]: value }));
    setProfileStatus({ type: "", text: "" });
  };

  const updatePasswordField = (key, value) => {
    setPasswordForm((prev) => ({ ...prev, [key]: value }));
    setPasswordStatus({ type: "", text: "" });
  };

  const saveProfile = async (event) => {
    event.preventDefault();
    const payload = {
      full_name: profileForm.full_name.trim(),
      username: profileForm.username.trim(),
      email: profileForm.email.trim(),
    };
    if (!payload.full_name || !payload.username || !payload.email) {
      setProfileStatus({ type: "error", text: "Please enter your full name, username, and email." });
      return;
    }

    setSavingProfile(true);
    setProfileStatus({ type: "", text: "" });
    try {
      const data = await apiFetch("/auth/me", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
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
      onAuthUserChange?.(updatedAuthUser);
      setProfileForm({
        full_name: updatedAuthUser.full_name || "",
        username: updatedAuthUser.username || "",
        email: updatedAuthUser.email || "",
      });
      setProfileStatus({ type: "success", text: "Profile updated successfully." });
    } catch (error) {
      setProfileStatus({
        type: "error",
        text: getAccountErrorMessage(error, "Unable to update your profile."),
      });
    } finally {
      setSavingProfile(false);
    }
  };

  const savePassword = async (event) => {
    event.preventDefault();
    const currentPassword = passwordForm.current_password;
    const newPassword = passwordForm.new_password;
    const confirmPassword = passwordForm.confirm_password;
    if (!currentPassword || !newPassword || !confirmPassword) {
      setPasswordStatus({ type: "error", text: "Please complete all password fields." });
      return;
    }
    if (newPassword.length < 6) {
      setPasswordStatus({ type: "error", text: "The new password must be at least 6 characters." });
      return;
    }
    if (newPassword !== confirmPassword) {
      setPasswordStatus({ type: "error", text: "The new passwords do not match." });
      return;
    }

    setSavingPassword(true);
    setPasswordStatus({ type: "", text: "" });
    try {
      await apiFetch("/auth/me/password", {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          current_password: currentPassword,
          new_password: newPassword,
        }),
      });
      setPasswordForm({ current_password: "", new_password: "", confirm_password: "" });
      setPasswordStatus({ type: "success", text: "Password updated successfully." });
    } catch (error) {
      setPasswordStatus({
        type: "error",
        text: getAccountErrorMessage(error, "Unable to change your password."),
      });
    } finally {
      setSavingPassword(false);
    }
  };

  const statusClass = (status) => (
    status.type ? `account-modal-status ${status.type}` : "account-modal-status"
  );

  return createPortal(
    <div className="account-modal-backdrop" role="presentation" onMouseDown={onClose}>
      <section
        className="account-modal"
        role="dialog"
        aria-modal="true"
        aria-labelledby="account-modal-title"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <div className="account-modal-header">
          <div className="account-modal-avatar" aria-hidden="true">
            {(authUser.full_name || authUser.username || "U").slice(0, 2).toUpperCase()}
          </div>
          <div className="account-modal-heading">
            <div className="account-modal-kicker">Personal account</div>
            <h2 id="account-modal-title">Edit profile</h2>
            <div className="account-modal-meta">@{authUser.username}</div>
          </div>
          <button type="button" className="account-modal-close" onClick={onClose} aria-label="Close">
            x
          </button>
        </div>

        <div className="account-modal-grid">
          <form className="account-modal-panel" onSubmit={saveProfile}>
            <div className="account-modal-panel-title">Personal information</div>
            <label className="label" htmlFor="profile-full-name">Full name</label>
            <input
              id="profile-full-name"
              className="input"
              value={profileForm.full_name}
              onChange={(event) => updateProfileField("full_name", event.target.value)}
              autoComplete="name"
            />
            <label className="label" htmlFor="profile-username">Username</label>
            <input
              id="profile-username"
              className="input"
              value={profileForm.username}
              onChange={(event) => updateProfileField("username", event.target.value)}
              autoComplete="username"
            />
            <label className="label" htmlFor="profile-email">Email</label>
            <input
              id="profile-email"
              className="input"
              type="email"
              value={profileForm.email}
              onChange={(event) => updateProfileField("email", event.target.value)}
              autoComplete="email"
              placeholder="email@example.com"
            />
            <div className={statusClass(profileStatus)}>{profileStatus.text}</div>
            <button className="btn btn-primary account-modal-submit" type="submit" disabled={savingProfile}>
              {savingProfile ? "Saving..." : "Save changes"}
            </button>
          </form>

          <form className="account-modal-panel" onSubmit={savePassword}>
            <div className="account-modal-panel-title">Security</div>
            <label className="label" htmlFor="current-password">Current password</label>
            <input
              id="current-password"
              className="input"
              type="password"
              value={passwordForm.current_password}
              onChange={(event) => updatePasswordField("current_password", event.target.value)}
              autoComplete="current-password"
            />
            <label className="label" htmlFor="new-password">New password</label>
            <input
              id="new-password"
              className="input"
              type="password"
              value={passwordForm.new_password}
              onChange={(event) => updatePasswordField("new_password", event.target.value)}
              autoComplete="new-password"
            />
            <label className="label" htmlFor="confirm-password">Confirm new password</label>
            <input
              id="confirm-password"
              className="input"
              type="password"
              value={passwordForm.confirm_password}
              onChange={(event) => updatePasswordField("confirm_password", event.target.value)}
              autoComplete="new-password"
            />
            <div className={statusClass(passwordStatus)}>{passwordStatus.text}</div>
            <button className="btn btn-primary account-modal-submit" type="submit" disabled={savingPassword}>
              {savingPassword ? "Updating..." : "Change password"}
            </button>
          </form>
        </div>
      </section>
    </div>,
    document.body
  );
}
