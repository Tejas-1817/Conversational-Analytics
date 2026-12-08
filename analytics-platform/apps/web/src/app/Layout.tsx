import React, { useState, useEffect, useRef } from 'react';
import { Link, useLocation, useNavigate } from 'react-router-dom';
import { Database, Activity, LogOut, MessageSquare, MessageSquarePlus, Users, LayoutDashboard, BarChart2, Bell, User as UserIcon, ChevronLeft, ChevronRight, Boxes, Building2 } from 'lucide-react';
import { useAuth } from '../contexts/AuthContext';

export const Layout = ({ children }: { children: React.ReactNode }) => {
  const location = useLocation();
  const navigate = useNavigate();
  const { user, logout } = useAuth();
  const [isCollapsed, setIsCollapsed] = useState(false);
  const [isProfileDropdownOpen, setIsProfileDropdownOpen] = useState(false);
  const profileDropdownRef = useRef<HTMLDivElement | null>(null);

  const handleLogout = () => {
    logout();
    navigate('/login');
  };

  const isAdmin = user?.role === 'ADMIN';

  // Close dropdowns on outside click
  useEffect(() => {
    const handleClickOutside = (event: MouseEvent) => {
      const target = event.target as Node;
      if (profileDropdownRef.current && !profileDropdownRef.current.contains(target)) {
        setIsProfileDropdownOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  return (
    <div className="app-container">
      {/* Sidebar */}
      <aside className={`sidebar ${isCollapsed ? 'collapsed' : ''}`} style={{ width: isCollapsed ? '48px' : '156px' }}>
        <div className="sidebar-header" style={{ justifyContent: 'center', padding: isCollapsed ? '0' : '0 0.625rem' }}>
          <div className="flex items-center" style={{ color: 'var(--primary)', justifyContent: 'center', gap: isCollapsed ? 0 : '0.4rem', overflow: 'hidden' }}>
            <BarChart2 size={18} style={{ flexShrink: 0 }} />
            {!isCollapsed && <span style={{ fontWeight: 700, fontSize: '0.82rem', whiteSpace: 'nowrap' }}>AnalyticsPlatform</span>}
          </div>
        </div>

        <nav className="sidebar-nav" style={{ padding: isCollapsed ? '0.75rem 0' : '0.75rem 0.5rem' }}>

          {/* New Chat Menu */}
          <Link
            to="/chat?new=true"
            onClick={() => {
              try { localStorage.removeItem('active_conversation_id'); } catch { }
              if (typeof window !== 'undefined') {
                window.dispatchEvent(new CustomEvent('app:new-chat'));
              }
            }}
            className={`sidebar-link ${location.pathname === '/chat' && location.search.includes('new=true') ? 'active' : ''}`}
            title="New Chat"
          >
            <MessageSquarePlus size={18} />
            {!isCollapsed && <span>New Chat</span>}
          </Link>

          {/* Chats Menu with Chevron Right */}
          <Link
            to="/chats"
            className={`sidebar-link ${location.pathname === '/chats' || (location.pathname === '/chat' && !location.search.includes('new=true')) ? 'active' : ''}`}
            title="Chats"
          >
            <MessageSquare size={18} />
            {!isCollapsed && <span>Chats</span>}
            {!isCollapsed && (
              <ChevronRight size={16} style={{ marginLeft: 'auto', opacity: 0.7 }} />
            )}
          </Link>

          {!isCollapsed && <div className="nav-group mt-3">Analytics</div>}
          <Link to="/dashboards" className={`sidebar-link ${location.pathname === '/dashboards' ? 'active' : ''}`} title="Dashboards">
            <LayoutDashboard size={18} />
            {!isCollapsed && <span>Dashboards</span>}
          </Link>
          <Link to="/domains" className={`sidebar-link ${location.pathname === '/domains' ? 'active' : ''}`} title="Domains">
            <Boxes size={18} />
            {!isCollapsed && <span>Domains</span>}
          </Link>

          {isAdmin && (
            <>
              {!isCollapsed && <div className="nav-group mt-4">Administration</div>}
              <Link to="/sources" className={`sidebar-link ${location.pathname === '/sources' ? 'active' : ''}`} title="Data Sources">
                <Database size={18} />
                {!isCollapsed && <span>Data Sources</span>}
              </Link>
              <Link to="/jobs" className={`sidebar-link ${location.pathname === '/jobs' ? 'active' : ''}`} title="Jobs">
                <Activity size={18} />
                {!isCollapsed && <span>Jobs</span>}
              </Link>
              <Link to="/users" className={`sidebar-link ${location.pathname === '/users' ? 'active' : ''}`} title="Users & Roles">
                <Users size={18} />
                {!isCollapsed && <span>Users & Roles</span>}
              </Link>
              <Link to="/enterprises" className={`sidebar-link ${location.pathname === '/enterprises' ? 'active' : ''}`} title="Enterprises">
                <Building2 size={18} />
                {!isCollapsed && <span>Enterprises</span>}
              </Link>
            </>
          )}
        </nav>

        <div style={{ padding: isCollapsed ? '0.75rem 0' : '0.75rem 0.5rem', borderTop: '1px solid var(--border-color)', display: 'flex', flexDirection: 'column', alignItems: 'center', gap: '2px' }}>
          <button
            type="button"
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: isCollapsed ? 'center' : 'flex-start',
              gap: isCollapsed ? 0 : '0.5rem',
              padding: isCollapsed ? 0 : '0.45rem 0.625rem',
              width: isCollapsed ? '36px' : '100%',
              height: isCollapsed ? '36px' : 'auto',
              margin: '0 auto',
              background: 'transparent',
              color: 'var(--text-muted)',
              textAlign: 'left',
              border: 'none',
              outline: 'none',
              boxShadow: 'none',
              cursor: 'pointer',
              fontSize: '0.85rem',
              fontWeight: 500,
              borderRadius: 'var(--radius-sm)',
              transition: 'color 0.15s ease',
            }}
            onMouseEnter={(e) => {
              e.currentTarget.style.color = 'var(--text-main)';
            }}
            onMouseLeave={(e) => {
              e.currentTarget.style.color = 'var(--text-muted)';
            }}
            title="Notifications"
          >
            <Bell size={18} />
            {!isCollapsed && <span>Notifications</span>}
          </button>

          <button
            onClick={() => setIsCollapsed(!isCollapsed)}
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: isCollapsed ? 'center' : 'flex-start',
              gap: isCollapsed ? 0 : '0.5rem',
              padding: isCollapsed ? 0 : '0.45rem 0.625rem',
              width: isCollapsed ? '36px' : '100%',
              height: isCollapsed ? '36px' : 'auto',
              margin: '0 auto',
              background: 'transparent',
              color: 'var(--text-muted)',
              textAlign: 'left',
              border: 'none',
              outline: 'none',
              boxShadow: 'none',
              cursor: 'pointer',
              fontSize: '0.85rem',
              fontWeight: 500,
              borderRadius: 'var(--radius-sm)',
              transition: 'color 0.15s ease',
            }}
            onMouseEnter={(e) => {
              e.currentTarget.style.color = 'var(--text-main)';
            }}
            onMouseLeave={(e) => {
              e.currentTarget.style.color = 'var(--text-muted)';
            }}
            title={isCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            {isCollapsed ? <ChevronRight size={18} /> : <ChevronLeft size={18} />}
            {!isCollapsed && <span>Collapse</span>}
          </button>
        </div>

        {/* User Profile Dropdown (lowest option in sidebar) */}
        <div
          ref={profileDropdownRef}
          style={{
            position: 'relative',
            padding: isCollapsed ? '0.5rem 0' : '0.5rem',
            borderTop: '1px solid var(--border-color)',
            display: 'flex',
            justifyContent: 'center',
          }}
        >
          <button
            type="button"
            onClick={() => setIsProfileDropdownOpen((prev) => !prev)}
            title={user?.role || 'User Profile'}
            style={{
              display: 'flex',
              alignItems: 'center',
              justifyContent: isCollapsed ? 'center' : 'flex-start',
              gap: isCollapsed ? 0 : '0.5rem',
              width: isCollapsed ? '36px' : '100%',
              background: 'none',
              border: 'none',
              outline: 'none',
              boxShadow: 'none',
              padding: isCollapsed ? '0.2rem' : '0.35rem 0.4rem',
              borderRadius: 'var(--radius-sm, 6px)',
              cursor: 'pointer',
              color: 'inherit',
              minWidth: 0,
            }}
            aria-label="User Profile"
            aria-expanded={isProfileDropdownOpen}
          >
            <div
              style={{
                width: '30px',
                height: '30px',
                borderRadius: '50%',
                background: 'var(--bg-hover)',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                color: 'var(--text-main)',
                flexShrink: 0,
              }}
            >
              <UserIcon size={15} />
            </div>
            {!isCollapsed && (
              <span style={{ fontSize: '0.78rem', color: 'var(--primary)', fontWeight: 600 }}>
                {user?.role}
              </span>
            )}
          </button>

          {/* Profile Dropdown Menu */}
          {isProfileDropdownOpen && (
            <div
              style={{
                position: 'absolute',
                bottom: 'calc(100% + 6px)',
                left: isCollapsed ? '4px' : '0.5rem',
                zIndex: 1000,
                minWidth: '200px',
                background: '#FFFFFF',
                border: '1px solid var(--border-color)',
                borderRadius: '8px',
                boxShadow: '0 8px 24px rgba(0, 0, 0, 0.12)',
                padding: '0.35rem',
                display: 'flex',
                flexDirection: 'column',
                gap: '2px',
              }}
            >
              <div
                style={{
                  padding: '0.5rem 0.65rem',
                  borderBottom: '1px solid var(--border-color)',
                  marginBottom: '0.25rem',
                }}
              >
                <div style={{ fontSize: '0.72rem', color: 'var(--text-muted)' }}>Signed in as</div>
                <div
                  style={{
                    fontSize: '0.825rem',
                    fontWeight: 600,
                    color: 'var(--text-main)',
                    overflow: 'hidden',
                    textOverflow: 'ellipsis',
                    whiteSpace: 'nowrap',
                  }}
                >
                  {user?.email}
                </div>
              </div>

              <button
                onClick={() => {
                  setIsProfileDropdownOpen(false);
                  handleLogout();
                }}
                style={{
                  display: 'flex',
                  alignItems: 'center',
                  gap: '0.625rem',
                  width: '100%',
                  padding: '0.5rem 0.65rem',
                  fontSize: '0.85rem',
                  color: '#ef4444',
                  background: 'transparent',
                  border: 'none',
                  outline: 'none',
                  boxShadow: 'none',
                  borderRadius: 'var(--radius-sm, 4px)',
                  cursor: 'pointer',
                  textAlign: 'left',
                  fontWeight: 500,
                  transition: 'color 0.15s ease',
                }}
                onMouseEnter={(e) => {
                  e.currentTarget.style.color = '#b91c1c';
                }}
                onMouseLeave={(e) => {
                  e.currentTarget.style.color = '#ef4444';
                }}
              >
                <LogOut size={16} />
                <span>Logout</span>
              </button>
            </div>
          )}
        </div>
      </aside>

      {/* Main Wrapper */}
      <div className="main-wrapper">
        {/* Content Area */}
        <main
          className="main-content"
          style={
            location.pathname === '/chat' || location.pathname === '/dashboards'
              ? { height: '100vh', display: 'flex', flexDirection: 'column', padding: 0, overflow: 'hidden' }
              : {}
          }
        >
          <div
            className="animate-fade-in"
            style={
              location.pathname === '/chat' || location.pathname === '/dashboards'
                ? { flex: 1, display: 'flex', flexDirection: 'column', height: '100%', minHeight: 0 }
                : {}
            }
          >
            {children}
          </div>
        </main>
      </div>
    </div>
  );
};
