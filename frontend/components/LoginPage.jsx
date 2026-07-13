import React, { useState, useEffect, useRef, useCallback } from "react";
import { API_BASE, apiHeaders } from "../utils/constants";

/* ── Keyframe CSS injected once ── */
const STYLES = `
@keyframes glow-pulse {
  0%,100% { box-shadow: 0 0 20px rgba(37,99,235,0.5), 0 0 60px rgba(14,165,233,0.3); }
  50%      { box-shadow: 0 0 40px rgba(37,99,235,0.9), 0 0 100px rgba(14,165,233,0.5); }
}
@keyframes logo-float {
  0%,100% { transform: translateY(0px) rotate(-2deg); }
  50%      { transform: translateY(-10px) rotate(2deg); }
}
@keyframes card-enter {
  0%   { opacity: 0; transform: perspective(800px) rotateX(12deg) translateY(40px); }
  100% { opacity: 1; transform: perspective(800px) rotateX(0deg) translateY(0px); }
}
@keyframes shine {
  0%   { left: -80%; }
  100% { left: 130%; }
}
`;

/* ── 3D tilt card ── */
function TiltCard({ children }) {
  const cardRef = useRef(null);
  const [tilt, setTilt] = useState({ x: 0, y: 0 });
  const [hovered, setHovered] = useState(false);

  const onMouseMove = useCallback((e) => {
    const rect = cardRef.current.getBoundingClientRect();
    const cx = rect.left + rect.width / 2;
    const cy = rect.top + rect.height / 2;
    const dx = (e.clientX - cx) / (rect.width / 2);
    const dy = (e.clientY - cy) / (rect.height / 2);
    setTilt({ x: dy * -8, y: dx * 8 });
  }, []);

  const onMouseLeave = useCallback(() => {
    setTilt({ x: 0, y: 0 });
    setHovered(false);
  }, []);

  return (
    <div
      ref={cardRef}
      onMouseMove={onMouseMove}
      onMouseEnter={() => setHovered(true)}
      onMouseLeave={onMouseLeave}
      style={{
        transform: `perspective(900px) rotateX(${tilt.x}deg) rotateY(${tilt.y}deg) scale(${hovered ? 1.02 : 1})`,
        transition: hovered ? "transform 0.1s ease" : "transform 0.5s ease",
        transformStyle: "preserve-3d",
        position: "relative",
        animation: "card-enter 0.7s cubic-bezier(0.23,1,0.32,1) both",
      }}
    >
      {/* Shine sweep */}
      <div style={{
        position: "absolute", top: 0, left: "-80%", width: "60%", height: "100%",
        background: "linear-gradient(105deg, transparent 40%, rgba(255,255,255,0.07) 50%, transparent 60%)",
        zIndex: 10, borderRadius: 20, pointerEvents: "none",
        animation: "shine 3.5s ease-in-out infinite",
      }} />
      {children}
    </div>
  );
}

/* ── Main page ── */
export default function LoginPage({ onLogin }) {
  const [mode, setMode] = useState("login");
  const [resetToken, setResetToken] = useState("");
  const [light, setLight] = useState(() => localStorage.getItem("theme") === "light");

  useEffect(() => {
    document.body.classList.toggle("light-mode", light);
    localStorage.setItem("theme", light ? "light" : "dark");
  }, [light]);

  useEffect(() => {
    const token = new URLSearchParams(window.location.search).get("reset_token");
    if (token) {
      setResetToken(token);
      setMode("reset");
    }
  }, []);

  const bg = light
    ? "radial-gradient(ellipse at 20% 50%, #dbeafe 0%, #eff6ff 40%, #f0f4f8 100%)"
    : "radial-gradient(ellipse at 20% 50%, #0a1628 0%, #060c1a 40%, #020712 100%)";

  const cardBg = light
    ? "rgba(255,255,255,0.88)"
    : "rgba(11,18,36,0.75)";

  const cardShadow = light
    ? "0 25px 60px rgba(37,99,235,0.12), inset 0 1px 0 rgba(255,255,255,0.8)"
    : "0 25px 60px rgba(0,0,0,0.6), inset 0 1px 0 rgba(255,255,255,0.06)";

  const tabBg = light ? "rgba(37,99,235,0.06)" : "rgba(255,255,255,0.04)";
  const tabInactive = light ? "rgba(71,85,105,0.7)" : "rgba(148,163,184,0.7)";
  const titleColor = light ? "#0f172a" : "#f0f6ff";
  const titleShadow = light ? "none" : "0 0 30px rgba(96,165,250,0.8)";
  const subtitleColor = light ? "#64748b" : "rgba(148,163,184,0.8)";
  const footerColor = light ? "rgba(100,116,139,0.7)" : "rgba(100,116,139,0.6)";

  return (
    <>
      <style>{STYLES}</style>
      <div style={{
        minHeight: "100vh",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        background: bg,
        position: "relative",
        overflowX: "hidden",
        overflowY: "auto",
        padding: "72px 0 28px",
        fontFamily: "var(--font-ui)",
        transition: "background 0.4s ease",
      }}>

        {/* Theme toggle — top right */}
        <button
          onClick={() => setLight((v) => !v)}
          title={light ? "Chuyển sang Dark Mode" : "Chuyển sang Light Mode"}
          style={{
            position: "fixed", top: 20, right: 20, zIndex: 100,
            width: 40, height: 40, borderRadius: 12,
            border: `1px solid ${light ? "rgba(37,99,235,0.2)" : "rgba(96,165,250,0.25)"}`,
            background: light ? "rgba(255,255,255,0.8)" : "rgba(11,18,36,0.7)",
            backdropFilter: "blur(12px)",
            cursor: "pointer", fontSize: 18,
            display: "flex", alignItems: "center", justifyContent: "center",
            boxShadow: light ? "0 2px 12px rgba(37,99,235,0.1)" : "0 2px 12px rgba(0,0,0,0.3)",
            transition: "all 0.25s",
          }}
        >
          {light ? "🌙" : "☀️"}
        </button>

        {/* Content */}
        <div style={{ position: "relative", zIndex: 10, width: "100%", maxWidth: 440, padding: "0 20px" }}>

          {/* Logo */}
          <div style={{ textAlign: "center", marginBottom: 36 }}>
            <div style={{ animation: "logo-float 4s ease-in-out infinite", display: "inline-block" }}>
              <div style={{
                width: 80, height: 80, borderRadius: 20, margin: "0 auto 12px",
                background: "linear-gradient(135deg, #1d4ed8, #0ea5e9)",
                display: "flex", alignItems: "center", justifyContent: "center",
                animation: "glow-pulse 3s ease-in-out infinite",
                position: "relative", overflow: "hidden",
              }}>
                <img src="/ORCAS_WHITE.png" alt="ORCAS" style={{ width: 56, height: 56, objectFit: "contain" }} />
              </div>
              <div style={{ fontSize: 26, fontWeight: 900, color: titleColor, letterSpacing: "0.12em", textShadow: titleShadow, transition: "color 0.3s" }}>
                ORCAS
              </div>
              <div style={{ fontSize: 11, color: subtitleColor, letterSpacing: "0.25em", textTransform: "uppercase", marginTop: 2, transition: "color 0.3s" }}>
                Analytics Platform
              </div>
            </div>
          </div>

          {/* 3D Card */}
          <TiltCard>
            <div style={{
              background: cardBg,
              backdropFilter: "blur(24px)",
              border: `1px solid ${light ? "rgba(37,99,235,0.18)" : "rgba(37,99,235,0.25)"}`,
              borderRadius: 20,
              padding: "32px 28px",
              boxShadow: cardShadow,
              transition: "background 0.4s, box-shadow 0.4s",
            }}>

              {/* Tab toggle */}
              <div style={{
                display: "flex",
                background: tabBg,
                borderRadius: 12,
                padding: 4,
                marginBottom: 28,
                border: `1px solid ${light ? "rgba(37,99,235,0.15)" : "rgba(37,99,235,0.2)"}`,
              }}>
                {["login", "register"].map((m) => (
                  <button key={m} onClick={() => {
                    setMode(m);
                    if (m === "login") setResetToken("");
                  }} style={{
                    flex: 1, padding: "9px 0", borderRadius: 9, border: "none",
                    cursor: "pointer", fontSize: 13, fontWeight: 700,
                    transition: "all 0.25s",
                    background: (mode === m || (m === "login" && (mode === "forgot" || mode === "reset")))
                      ? "linear-gradient(135deg, #1d4ed8, #0ea5e9)"
                      : "transparent",
                    color: (mode === m || (m === "login" && (mode === "forgot" || mode === "reset"))) ? "#fff" : tabInactive,
                    boxShadow: (mode === m || (m === "login" && (mode === "forgot" || mode === "reset"))) ? "0 4px 15px rgba(37,99,235,0.4)" : "none",
                  }}>
                    {m === "login" ? "Đăng nhập" : "Đăng ký"}
                  </button>
                ))}
              </div>

              {mode === "register" ? (
                <RegisterForm onDone={() => setMode("login")} light={light} />
              ) : mode === "forgot" ? (
                <ForgotPasswordForm
                  light={light}
                  onBack={() => setMode("login")}
                  onResetReady={(token) => {
                    setResetToken(token);
                    setMode("reset");
                  }}
                />
              ) : mode === "reset" ? (
                <ResetPasswordForm
                  light={light}
                  initialToken={resetToken}
                  onBack={() => setMode("login")}
                  onDone={() => {
                    setResetToken("");
                    const url = new URL(window.location.href);
                    url.searchParams.delete("reset_token");
                    window.history.replaceState({}, "", `${url.pathname}${url.search}`);
                    setMode("login");
                  }}
                />
              ) : (
                <LoginForm onLogin={onLogin} onForgot={() => setMode("forgot")} light={light} />
              )}
            </div>
          </TiltCard>

          <div style={{ textAlign: "center", marginTop: 20, fontSize: 11, color: footerColor, letterSpacing: "0.05em", transition: "color 0.3s" }}>
            ORCAS Analytics · Powered by TikTok Data
          </div>
        </div>
      </div>
    </>
  );
}

/* ── Shared input / label ── */
function getInputStyle(light) {
  return {
    width: "100%",
    boxSizing: "border-box",
    background: light ? "#ffffff" : "rgba(255,255,255,0.05)",
    border: `1px solid ${light ? "rgba(37,99,235,0.22)" : "rgba(37,99,235,0.25)"}`,
    borderRadius: 10,
    padding: "10px 14px",
    color: light ? "#0f172a" : "#f0f6ff",
    fontSize: 14,
    outline: "none",
    transition: "border-color 0.2s, box-shadow 0.2s, background 0.3s, color 0.3s",
  };
}

function getLabelStyle(light) {
  return {
    display: "block",
    fontSize: 11,
    fontWeight: 700,
    color: light ? "#64748b" : "rgba(148,163,184,0.8)",
    letterSpacing: "0.08em",
    textTransform: "uppercase",
    marginBottom: 6,
    transition: "color 0.3s",
  };
}

function getLinkButtonStyle(light) {
  return {
    alignSelf: "flex-end",
    border: "none",
    background: "transparent",
    color: light ? "#2563eb" : "#60a5fa",
    cursor: "pointer",
    fontSize: 13,
    fontWeight: 700,
    padding: "0 2px",
    marginTop: -6,
    transition: "color 0.2s",
  };
}

function StyledInput({ light, ...props }) {
  const [focused, setFocused] = useState(false);
  return (
    <input
      {...props}
      style={{
        ...getInputStyle(light),
        borderColor: focused ? "#3b82f6" : (light ? "rgba(37,99,235,0.22)" : "rgba(37,99,235,0.25)"),
        boxShadow: focused ? "0 0 0 3px rgba(37,99,235,0.2)" : "none",
        ...props.style,
      }}
      onFocus={() => setFocused(true)}
      onBlur={() => setFocused(false)}
    />
  );
}

function PasswordVisibilityIcon({ visible }) {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      width="18"
      height="18"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      {visible ? (
        <>
          <path d="M3 3l18 18" />
          <path d="M10.6 10.6a2 2 0 0 0 2.8 2.8" />
          <path d="M9.5 5.2A10.9 10.9 0 0 1 12 5c5 0 9 4.5 10 7a12.6 12.6 0 0 1-3.1 4.3" />
          <path d="M6.4 6.4A12.4 12.4 0 0 0 2 12c1 2.5 5 7 10 7a10.7 10.7 0 0 0 4.1-.8" />
        </>
      ) : (
        <>
          <path d="M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12Z" />
          <circle cx="12" cy="12" r="3" />
        </>
      )}
    </svg>
  );
}

function PasswordInput({ light, ...props }) {
  const [visible, setVisible] = useState(false);
  const toggleLabel = visible ? "Ẩn mật khẩu" : "Hiện mật khẩu";

  return (
    <div style={{ position: "relative" }}>
      <StyledInput
        {...props}
        light={light}
        type={visible ? "text" : "password"}
        style={{ paddingRight: 46, ...props.style }}
      />
      <button
        type="button"
        aria-label={toggleLabel}
        title={toggleLabel}
        onMouseDown={(e) => e.preventDefault()}
        onClick={() => setVisible((value) => !value)}
        style={{
          position: "absolute",
          right: 6,
          top: "50%",
          transform: "translateY(-50%)",
          width: 34,
          height: 34,
          border: "none",
          borderRadius: 8,
          background: "transparent",
          color: light ? "#64748b" : "rgba(148,163,184,0.82)",
          cursor: "pointer",
          display: "inline-flex",
          alignItems: "center",
          justifyContent: "center",
          transition: "color 0.2s, background 0.2s",
        }}
      >
        <PasswordVisibilityIcon visible={visible} />
      </button>
    </div>
  );
}

/* ── Login form ── */
function LoginForm({ onLogin, onForgot, light }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      const res = await fetch(`${API_BASE}/auth/login`, {
        method: "POST",
        headers: apiHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ username: username.trim(), password }),
      });
      const data = await res.json();
      if (!res.ok) { setError(data.detail || "Đăng nhập thất bại"); return; }
      const authPayload = {
        username: data.username,
        full_name: data.full_name,
        email: data.email,
        role: data.role,
        seller_name: data.seller_name || "",
      };
      localStorage.setItem("auth_token", data.token);
      localStorage.setItem("auth_user", JSON.stringify(authPayload));
      onLogin(authPayload);
    } catch {
      setError("Không kết nối được server");
    } finally {
      setLoading(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div>
        <label style={getLabelStyle(light)}>Tên đăng nhập hoặc email</label>
        <StyledInput light={light} placeholder="username" value={username} onChange={(e) => setUsername(e.target.value)} autoFocus autoComplete="username" />
      </div>
      <div>
        <label style={getLabelStyle(light)}>Mật khẩu</label>
        <PasswordInput light={light} placeholder="••••••••" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
      </div>
      <button type="button" onClick={onForgot} style={getLinkButtonStyle(light)}>
        Quên mật khẩu?
      </button>
      {error && <ErrorBox>{error}</ErrorBox>}
      <SubmitButton loading={loading}>{loading ? "Đang đăng nhập..." : "Đăng nhập"}</SubmitButton>
    </form>
  );
}

/* ── Register form ── */
function ForgotPasswordForm({ onBack, onResetReady, light }) {
  const [email, setEmail] = useState("");
  const [resetToken, setResetToken] = useState("");
  const [resetUrl, setResetUrl] = useState("");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    setSuccess("");
    setResetToken("");
    setResetUrl("");

    const normalizedEmail = email.trim();
    if (!normalizedEmail) { setError("Vui lòng nhập email"); return; }
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(normalizedEmail)) { setError("Email không hợp lệ"); return; }

    setLoading(true);
    try {
      const res = await fetch(`${API_BASE}/auth/forgot-password`, {
        method: "POST",
        headers: apiHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ email: normalizedEmail }),
      });
      const data = await res.json();
      if (!res.ok) { setError(data.detail || "Không thể tạo yêu cầu đặt lại mật khẩu"); return; }

      setSuccess(data.debug_message || data.message || "Nếu email tồn tại, hướng dẫn đặt lại mật khẩu đã được gửi.");
      if (data.reset_token) {
        setResetToken(data.reset_token);
        setResetUrl(data.reset_url || "");
      }
    } catch {
      setError("Không kết nối được server");
    } finally {
      setLoading(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div>
        <label style={getLabelStyle(light)}>Email tài khoản</label>
        <StyledInput light={light} type="email" placeholder="you@example.com" value={email} onChange={(e) => setEmail(e.target.value)} autoFocus autoComplete="email" />
      </div>
      {error && <ErrorBox>{error}</ErrorBox>}
      {success && <SuccessBox>{success}</SuccessBox>}
      {resetUrl && (
        <div style={{
          fontSize: 12,
          color: light ? "#475569" : "rgba(203,213,225,0.78)",
          background: light ? "rgba(37,99,235,0.06)" : "rgba(96,165,250,0.08)",
          border: `1px solid ${light ? "rgba(37,99,235,0.16)" : "rgba(96,165,250,0.16)"}`,
          borderRadius: 10,
          padding: "10px 12px",
          wordBreak: "break-all",
        }}>
          {resetUrl}
        </div>
      )}
      {resetToken && (
        <SecondaryButton type="button" onClick={() => onResetReady(resetToken)} light={light}>
          Đặt mật khẩu mới
        </SecondaryButton>
      )}
      <SubmitButton loading={loading}>{loading ? "Đang kiểm tra..." : "Gửi yêu cầu"}</SubmitButton>
      <button type="button" onClick={onBack} style={getLinkButtonStyle(light)}>
        Quay lại đăng nhập
      </button>
    </form>
  );
}

function ResetPasswordForm({ initialToken, onBack, onDone, light }) {
  const [token, setToken] = useState(initialToken || "");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    setToken(initialToken || "");
  }, [initialToken]);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    setSuccess("");

    if (!token.trim()) { setError("Thiếu token đặt lại mật khẩu"); return; }
    if (password.length < 6) { setError("Mật khẩu mới phải có ít nhất 6 ký tự"); return; }
    if (password !== confirm) { setError("Mật khẩu xác nhận không khớp"); return; }

    setLoading(true);
    try {
      const res = await fetch(`${API_BASE}/auth/reset-password`, {
        method: "POST",
        headers: apiHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ token: token.trim(), new_password: password }),
      });
      const data = await res.json();
      if (!res.ok) { setError(data.detail || "Không thể đặt lại mật khẩu"); return; }
      setSuccess("Đổi mật khẩu thành công. Bạn có thể đăng nhập lại.");
      setPassword("");
      setConfirm("");
      setTimeout(onDone, 1300);
    } catch {
      setError("Không kết nối được server");
    } finally {
      setLoading(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div>
        <label style={getLabelStyle(light)}>Token đặt lại mật khẩu</label>
        <StyledInput light={light} value={token} onChange={(e) => setToken(e.target.value)} autoFocus={!initialToken} autoComplete="one-time-code" />
      </div>
      <div>
        <label style={getLabelStyle(light)}>Mật khẩu mới</label>
        <StyledInput light={light} type="password" placeholder="Tối thiểu 6 ký tự" value={password} onChange={(e) => setPassword(e.target.value)} autoFocus={Boolean(initialToken)} autoComplete="new-password" />
      </div>
      <div>
        <label style={getLabelStyle(light)}>Xác nhận mật khẩu mới</label>
        <StyledInput light={light} type="password" placeholder="Nhập lại mật khẩu" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="new-password" />
      </div>
      {error && <ErrorBox>{error}</ErrorBox>}
      {success && <SuccessBox>{success}</SuccessBox>}
      <SubmitButton loading={loading}>{loading ? "Đang đổi mật khẩu..." : "Đổi mật khẩu"}</SubmitButton>
      <button type="button" onClick={onBack} style={getLinkButtonStyle(light)}>
        Quay lại đăng nhập
      </button>
    </form>
  );
}

function RegisterForm({ onDone, light }) {
  const [fullName, setFullName] = useState("");
  const [username, setUsername] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError(""); setSuccess("");
    if (!email.trim()) { setError("Email is required"); return; }
    if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email.trim())) { setError("Invalid email"); return; }
    if (password !== confirm) { setError("Mật khẩu xác nhận không khớp"); return; }
    if (password.length < 6) { setError("Mật khẩu phải có ít nhất 6 ký tự"); return; }
    setLoading(true);
    try {
      const res = await fetch(`${API_BASE}/auth/register`, {
        method: "POST",
        headers: apiHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({
          full_name: fullName.trim(),
          username: username.trim(),
          email: email.trim(),
          password,
        }),
      });
      const data = await res.json();
      if (!res.ok) { setError(data.detail || "Đăng ký thất bại"); return; }
      setSuccess("Đăng ký thành công, vui lòng chờ admin duyệt.");
      setTimeout(onDone, 2200);
    } catch {
      setError("Không kết nối được server");
    } finally {
      setLoading(false);
    }
  };

  return (
    <form onSubmit={handleSubmit} style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div>
        <label style={getLabelStyle(light)}>Họ và tên</label>
        <StyledInput light={light} placeholder="Nguyễn Văn A" value={fullName} onChange={(e) => setFullName(e.target.value)} autoFocus />
      </div>
      <div>
        <label style={getLabelStyle(light)}>Tên đăng nhập</label>
        <StyledInput light={light} placeholder="username" value={username} onChange={(e) => setUsername(e.target.value)} autoComplete="username" />
      </div>
      <div>
        <label style={getLabelStyle(light)}>Email</label>
        <StyledInput light={light} type="email" placeholder="you@example.com" value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" />
      </div>
      <div>
        <label style={getLabelStyle(light)}>Mật khẩu</label>
        <StyledInput light={light} type="password" placeholder="Tối thiểu 6 ký tự" value={password} onChange={(e) => setPassword(e.target.value)} autoComplete="new-password" />
      </div>
      <div>
        <label style={getLabelStyle(light)}>Xác nhận mật khẩu</label>
        <StyledInput light={light} type="password" placeholder="Nhập lại mật khẩu" value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="new-password" />
      </div>
      {error && <ErrorBox>{error}</ErrorBox>}
      {success && <SuccessBox>{success}</SuccessBox>}
      <SubmitButton loading={loading}>{loading ? "Đang tạo tài khoản..." : "Tạo tài khoản"}</SubmitButton>
    </form>
  );
}

/* ── Shared UI bits ── */
function ErrorBox({ children }) {
  return (
    <div style={{ fontSize: 13, color: "#f87171", padding: "9px 13px", background: "rgba(239,68,68,0.1)", borderRadius: 9, border: "1px solid rgba(239,68,68,0.25)" }}>
      {children}
    </div>
  );
}

function SuccessBox({ children }) {
  return (
    <div style={{ fontSize: 13, color: "#4ade80", padding: "9px 13px", background: "rgba(34,197,94,0.1)", borderRadius: 9, border: "1px solid rgba(34,197,94,0.25)" }}>
      {children}
    </div>
  );
}

function SubmitButton({ children, loading }) {
  return (
    <button
      type="submit"
      disabled={loading}
      style={{
        width: "100%", padding: "11px 0", fontSize: 14, fontWeight: 700,
        borderRadius: 11, border: "none", cursor: loading ? "not-allowed" : "pointer",
        background: loading
          ? "rgba(37,99,235,0.4)"
          : "linear-gradient(135deg, #1d4ed8 0%, #0ea5e9 100%)",
        color: "#fff",
        boxShadow: loading ? "none" : "0 4px 20px rgba(37,99,235,0.5)",
        transition: "all 0.2s",
        marginTop: 4,
        letterSpacing: "0.03em",
      }}
    >
      {children}
    </button>
  );
}

function SecondaryButton({ children, light, ...props }) {
  return (
    <button
      {...props}
      style={{
        width: "100%",
        padding: "10px 0",
        fontSize: 13,
        fontWeight: 800,
        borderRadius: 11,
        cursor: "pointer",
        background: light ? "rgba(37,99,235,0.08)" : "rgba(96,165,250,0.1)",
        color: light ? "#1d4ed8" : "#93c5fd",
        border: `1px solid ${light ? "rgba(37,99,235,0.22)" : "rgba(96,165,250,0.24)"}`,
        transition: "all 0.2s",
        ...props.style,
      }}
    >
      {children}
    </button>
  );
}
