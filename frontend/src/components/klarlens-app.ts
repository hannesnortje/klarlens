import { LitElement, html, css, type TemplateResult } from 'lit';
import { customElement, state, property } from 'lit/decorators.js';

type ViewName = 'inbox' | 'crm' | 'rubrics' | 'jobs' | 'sources' | 'ai-settings';

import { installAuthFetch, isAuthenticated, logout, authorizeWsUrl } from '../auth';
import './login-screen';
import './email-list';
import './email-detail';
import './rubric-editor';
import './run-dashboard';
import './crm-deals';
import './source-config';
import './ai-settings';

// Wrap window.fetch once so every component's API call carries the Bearer token.
installAuthFetch();

@customElement('klarlens-app')
export class KlarlensApp extends LitElement {
  @state() private currentView: ViewName = 'inbox';
  @state() private selectedEmailId: string | null = null;
  @state() private notification: { subject: string; sender: string } | null = null;
  @state() private wsConnected = false;
  // Reflected so CSS can drop the dashboard grid on the login screen.
  @property({ type: Boolean, reflect: true }) authed = isAuthenticated();
  // Mobile hamburger menu; reflected so CSS can show the dropdown panel.
  @property({ type: Boolean, reflect: true, attribute: 'menu-open' }) menuOpen = false;

  private ws: WebSocket | null = null;
  private onAuthChanged = () => {
    this.authed = isAuthenticated();
    if (this.authed) {
      this.connectInboxWebSocket();
    } else if (this.ws) {
      this.ws.close();
      this.ws = null;
    }
  };

  static styles = css`
    * {
      box-sizing: border-box;
    }

    :host {
      display: grid;
      /* minmax(0, 1fr): keep deep children's min-content from widening the column */
      grid-template-columns: 240px minmax(0, 1fr);
      width: 100vw;
      height: 100vh;
      background-color: var(--bg-app);
      color: var(--color-text);
      overflow: hidden;
      box-sizing: border-box;
    }

    /* When logged out, drop the dashboard grid so the login screen can center full-width */
    :host(:not([authed])) {
      display: block;
      height: 100vh;
    }

    /* Sidebar Styles */
    aside {
      background-color: var(--bg-sidebar);
      border-right: 1px solid var(--border-color);
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      padding: 1.5rem 1rem;
      height: 100%;
      box-sizing: border-box;
    }

    .logo-container {
      display: flex;
      align-items: center;
      gap: 0.75rem;
      margin-bottom: 2.5rem;
      padding-left: 0.5rem;
    }

    .logo-icon {
      width: 32px;
      height: 32px;
      fill: none;
      stroke: var(--color-primary);
      stroke-width: 2;
    }

    .logo-text {
      font-size: 1.25rem;
      font-weight: 700;
      letter-spacing: -0.5px;
      color: var(--color-text-light);
    }

    .logo-badge {
      font-size: 0.65rem;
      font-weight: 600;
      background-color: var(--color-primary-glow);
      color: var(--color-primary);
      padding: 2px 6px;
      border-radius: 4px;
      border: 1px solid rgba(99, 102, 241, 0.3);
    }

    /* Fills the sidebar below the logo; on mobile it becomes the dropdown panel */
    .sidebar-menu {
      flex: 1;
      display: flex;
      flex-direction: column;
      min-height: 0;
    }

    /* Hamburger — mobile only */
    .menu-toggle {
      display: none;
      align-items: center;
      justify-content: center;
      width: 44px;
      height: 44px;
      background: none;
      border: 1px solid var(--border-color);
      border-radius: var(--radius-sm);
      color: var(--color-text-light);
      cursor: pointer;
    }

    .menu-toggle svg {
      width: 22px;
      height: 22px;
      fill: none;
      stroke: currentColor;
      stroke-width: 2;
    }

    .menu-toggle:focus-visible {
      outline: 2px solid var(--color-primary);
      outline-offset: 2px;
    }

    nav {
      display: flex;
      flex-direction: column;
      gap: 0.5rem;
      flex-grow: 1;
    }

    .nav-item {
      display: flex;
      align-items: center;
      gap: 0.75rem;
      padding: 0.75rem 1rem;
      border-radius: var(--radius-sm);
      cursor: pointer;
      color: var(--color-text-muted);
      font-weight: 500;
      transition: var(--transition-fast);
      border: 1px solid transparent;
      /* button reset */
      width: 100%;
      background: none;
      font-family: inherit;
      font-size: inherit;
      text-align: left;
    }

    .nav-item:focus-visible,
    .logout-btn:focus-visible,
    .toast-close:focus-visible {
      outline: 2px solid var(--color-primary);
      outline-offset: 2px;
    }

    .nav-item:hover {
      color: var(--color-text-light);
      background-color: var(--bg-surface-hover);
    }

    .nav-item.active {
      color: var(--color-text-light);
      background-color: var(--bg-surface);
      border-color: var(--border-color);
      box-shadow: var(--shadow-sm);
    }

    .nav-item svg {
      width: 20px;
      height: 20px;
      fill: none;
      stroke: currentColor;
      stroke-width: 2;
    }

    /* System Status Footer */
    .system-status {
      display: flex;
      flex-direction: column;
      gap: 0.5rem;
      padding: 0.75rem;
      border-radius: var(--radius-md);
      background-color: rgba(255, 255, 255, 0.02);
      border: 1px solid var(--border-color);
    }

    .status-row {
      display: flex;
      align-items: center;
      gap: 0.5rem;
      font-size: 0.75rem;
      color: var(--color-text-muted);
    }

    .status-indicator {
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background-color: var(--color-danger);
    }

    .status-indicator.online {
      background-color: var(--color-success);
      box-shadow: 0 0 8px var(--color-success);
    }

    .logout-btn {
      margin-top: 0.5rem;
      display: flex;
      align-items: center;
      gap: 0.5rem;
      width: 100%;
      padding: 0.6rem 0.75rem;
      background: transparent;
      border: 1px solid var(--border-color);
      border-radius: var(--radius-md);
      color: var(--color-text-muted);
      font-size: 0.8rem;
      font-weight: 500;
      cursor: pointer;
      transition: var(--transition-fast);
    }
    .logout-btn:hover {
      color: var(--color-danger);
      border-color: var(--color-danger);
    }
    .logout-btn svg { width: 16px; height: 16px; fill: none; stroke: currentColor; stroke-width: 2; }

    /* Main Container */
    main {
      display: flex;
      flex-direction: column;
      height: 100%;
      min-width: 0;
      overflow: hidden;
      position: relative;
    }

    /* Toast Notification */
    .toast {
      position: absolute;
      top: 1.5rem;
      right: 1.5rem;
      background-color: var(--bg-surface);
      border: 1px solid var(--color-primary);
      border-radius: var(--radius-md);
      padding: 1rem 1.25rem;
      box-shadow: var(--shadow-lg);
      z-index: 1000;
      max-width: 360px;
      display: flex;
      flex-direction: column;
      gap: 0.25rem;
      animation: slideIn var(--transition-normal);
    }

    .toast-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-weight: 600;
      font-size: 0.85rem;
      color: var(--color-primary);
    }

    .toast-close {
      cursor: pointer;
      color: var(--color-text-muted);
      border: none;
      background: none;
      font-size: 1rem;
    }

    .toast-body {
      font-size: 0.8rem;
      color: var(--color-text-light);
      word-break: break-all;
    }

    @keyframes slideIn {
      from { transform: translateY(-20px); opacity: 0; }
      to { transform: translateY(0); opacity: 1; }
    }

    @media (max-width: 768px) {
      :host {
        grid-template-columns: minmax(0, 1fr);
        grid-template-rows: auto 1fr;
        height: 100vh;
      }
      aside {
        flex-direction: row;
        width: 100%;
        height: auto;
        padding: 0.6rem 1rem;
        border-right: none;
        border-bottom: 1px solid var(--border-color);
        align-items: center;
        /* anchor for the dropdown panel */
        position: relative;
      }
      .sidebar-top {
        display: flex;
        align-items: center;
        justify-content: space-between;
        width: 100%;
      }
      .logo-container {
        margin-bottom: 0;
        padding-left: 0;
      }
      .menu-toggle {
        display: flex;
      }
      /* Closed: only the top bar shows. Open: full-width dropdown with every
         nav item, the status indicators, and Sign out — nothing unreachable. */
      .sidebar-menu {
        display: none;
      }
      :host([menu-open]) .sidebar-menu {
        display: flex;
        flex-direction: column;
        gap: 1rem;
        position: absolute;
        top: 100%;
        left: 0;
        right: 0;
        background-color: var(--bg-sidebar);
        border-bottom: 1px solid var(--border-color);
        box-shadow: var(--shadow-lg);
        padding: 0.75rem 1rem 1rem;
        z-index: 200;
      }
      :host([menu-open]) nav {
        flex-grow: 0;
      }
      .nav-item {
        /* comfortable touch rows in the dropdown */
        padding: 0.85rem 1rem;
      }
    }
  `;

  connectedCallback() {
    super.connectedCallback();
    window.addEventListener('auth-changed', this.onAuthChanged);
    if (this.authed) {
      this.connectInboxWebSocket();
    }

    // Check if redirecting from Google OAuth
    const params = new URLSearchParams(window.location.search);
    const tab = params.get('tab');
    if (tab === 'sources') {
      this.currentView = 'sources';
      window.history.replaceState({}, document.title, window.location.pathname);
    }
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    window.removeEventListener('auth-changed', this.onAuthChanged);
    if (this.ws) this.ws.close();
  }

  private handleLogout() {
    this.menuOpen = false;
    logout();
  }

  private connectInboxWebSocket() {
    if (!this.authed) return;
    const loc = window.location;
    const proto = loc.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = authorizeWsUrl(`${proto}//${loc.host}/ws/inbox`);

    this.ws = new WebSocket(wsUrl);

    this.ws.onopen = () => {
      this.wsConnected = true;
    };

    this.ws.onmessage = (event) => {
      try {
        const payload = JSON.parse(event.data);
        if (payload.event === 'new_opportunity') {
          this.triggerNotification({
            subject: payload.subject,
            sender: payload.sender
          });
          // Dispatch event so that email-list component refreshes automatically
          this.dispatchEvent(new CustomEvent('inbox-refresh', { bubbles: true, composed: true }));
        }
      } catch (e) {
        console.error("Error reading WebSocket inbox event:", e);
      }
    };

    this.ws.onclose = () => {
      this.wsConnected = false;
      // Retry connection after 5 seconds, only while still authenticated
      if (this.authed) {
        setTimeout(() => this.connectInboxWebSocket(), 5000);
      }
    };
  }

  private triggerNotification(item: { subject: string; sender: string }) {
    this.notification = item;
    // Auto dismiss after 7 seconds
    setTimeout(() => {
      if (this.notification === item) {
        this.notification = null;
      }
    }, 7000);
  }

  private setView(view: ViewName) {
    this.currentView = view;
    this.selectedEmailId = null;
    this.menuOpen = false;
  }

  private get navItems(): { view: ViewName; label: string; icon: TemplateResult }[] {
    return [
      {
        view: 'inbox',
        label: 'Inbox Triage',
        icon: html`<svg viewBox="0 0 24 24" aria-hidden="true">
          <rect x="3" y="4" width="18" height="16" rx="2" ry="2"></rect>
          <polyline points="3,6 12,13 21,6"></polyline>
        </svg>`,
      },
      {
        view: 'crm',
        label: 'CRM Leads',
        icon: html`<svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M17 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v-2"></path>
          <circle cx="9" cy="7" r="4"></circle>
          <path d="M23 21v-2a4 4 0 0 0-3-3.87"></path>
          <path d="M16 3.13a4 4 0 0 1 0 7.75"></path>
        </svg>`,
      },
      {
        view: 'rubrics',
        label: 'Rubrics Config',
        icon: html`<svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8z"></path>
          <polyline points="14,2 14,8 20,8"></polyline>
          <line x1="16" y1="13" x2="8" y2="13"></line>
          <line x1="16" y1="17" x2="8" y2="17"></line>
          <polyline points="10,9 9,9 8,9"></polyline>
        </svg>`,
      },
      {
        view: 'jobs',
        label: 'Backlog Runs',
        icon: html`<svg viewBox="0 0 24 24" aria-hidden="true">
          <line x1="18" y1="20" x2="18" y2="10"></line>
          <line x1="12" y1="20" x2="12" y2="4"></line>
          <line x1="6" y1="20" x2="6" y2="14"></line>
        </svg>`,
      },
      {
        view: 'sources',
        label: 'Data Sources',
        icon: html`<svg viewBox="0 0 24 24" aria-hidden="true">
          <path d="M12 22c5.523 0 10-2.239 10-5s-4.477-5-10-5S2 14.239 2 17s4.477 5 10 5z"></path>
          <path d="M22 17V9c0-2.761-4.477-5-10-5S2 6.239 2 9v8"></path>
          <path d="M2 13c0 2.761 4.477 5 10 5s10-2.239 10-5"></path>
        </svg>`,
      },
      {
        view: 'ai-settings',
        label: 'AI Settings',
        icon: html`<svg viewBox="0 0 24 24" aria-hidden="true">
          <circle cx="12" cy="12" r="3"></circle>
          <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"></path>
        </svg>`,
      },
    ];
  }

  private handleEmailSelect(e: CustomEvent) {
    this.selectedEmailId = e.detail.id;
  }

  private handleCloseDetail() {
    this.selectedEmailId = null;
  }

  private handleJobSyncTrigger() {
    this.setView('jobs');
  }

  render() {
    if (!this.authed) {
      return html`<login-screen></login-screen>`;
    }
    return html`
      <aside>
        <div class="sidebar-top">
          <div class="logo-container">
            <svg class="logo-icon" viewBox="0 0 24 24">
              <circle cx="12" cy="12" r="9"></circle>
              <circle cx="12" cy="12" r="5"></circle>
              <circle cx="12" cy="12" r="1"></circle>
            </svg>
            <span class="logo-text">klarlens</span>
            <span class="logo-badge">BI</span>
          </div>
          <button
            class="menu-toggle"
            title="Open menu"
            aria-label="Menu"
            aria-expanded=${this.menuOpen ? 'true' : 'false'}
            @click=${() => (this.menuOpen = !this.menuOpen)}
          >
            ${this.menuOpen
              ? html`<svg viewBox="0 0 24 24" aria-hidden="true">
                  <line x1="18" y1="6" x2="6" y2="18"></line>
                  <line x1="6" y1="6" x2="18" y2="18"></line>
                </svg>`
              : html`<svg viewBox="0 0 24 24" aria-hidden="true">
                  <line x1="3" y1="6" x2="21" y2="6"></line>
                  <line x1="3" y1="12" x2="21" y2="12"></line>
                  <line x1="3" y1="18" x2="21" y2="18"></line>
                </svg>`}
          </button>
        </div>

        <div class="sidebar-menu">
          <nav aria-label="Primary">
            ${this.navItems.map(
              (item) => html`
                <button
                  class="nav-item ${this.currentView === item.view ? 'active' : ''}"
                  aria-current=${this.currentView === item.view ? 'page' : 'false'}
                  @click=${() => this.setView(item.view)}
                >
                  ${item.icon} ${item.label}
                </button>
              `,
            )}
          </nav>

          <div class="system-status">
            <div class="status-row">
              <span class="status-indicator ${this.wsConnected ? 'online' : ''}"></span>
              <span>Live Agent Sync: ${this.wsConnected ? 'Connected' : 'Offline'}</span>
            </div>
            <div class="status-row">
              <span class="status-indicator online"></span>
              <span>PII Scrubbing: Active</span>
            </div>
            <button class="logout-btn" title="Sign out of the dashboard" @click=${this.handleLogout} aria-label="Sign out">
              <svg viewBox="0 0 24 24">
                <path d="M9 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h4"></path>
                <polyline points="16 17 21 12 16 7"></polyline>
                <line x1="21" y1="12" x2="9" y2="12"></line>
              </svg>
              Sign out
            </button>
          </div>
        </div>
      </aside>

      <main @email-selected=${this.handleEmailSelect} @trigger-sync=${this.handleJobSyncTrigger}>
        ${this.currentView === 'inbox' 
          ? html`
              <email-list 
                .selectedId=${this.selectedEmailId}
                @close-detail=${this.handleCloseDetail}
              ></email-list>
            ` 
          : ''}

        ${this.currentView === 'crm' 
          ? html`<crm-deals></crm-deals>` 
          : ''}
          
        ${this.currentView === 'rubrics' 
          ? html`<rubric-editor></rubric-editor>` 
          : ''}

        ${this.currentView === 'jobs' 
          ? html`<run-dashboard></run-dashboard>` 
          : ''}

        ${this.currentView === 'sources' 
          ? html`<source-config></source-config>` 
          : ''}

        ${this.currentView === 'ai-settings'
          ? html`<ai-settings></ai-settings>`
          : ''}

        ${this.notification
          ? html`
              <div class="toast" role="status" aria-live="polite">
                <div class="toast-header">
                  <span>✨ New Opportunity Detected</span>
                  <button
                    class="toast-close"
                    title="Dismiss notification"
                    aria-label="Dismiss notification"
                    @click=${() => (this.notification = null)}
                  >&times;</button>
                </div>
                <div class="toast-body">
                  <strong>${this.notification.sender}</strong><br/>
                  ${this.notification.subject}
                </div>
              </div>
            ` 
          : ''}
      </main>
    `;
  }
}
