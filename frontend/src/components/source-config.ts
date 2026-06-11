import { LitElement, html, css } from 'lit';
import { customElement, state } from 'lit/decorators.js';
import { authorizeWsUrl } from '../auth';

interface DataSource {
  id: string;
  name: string;
  source_type: string;
  config: Record<string, any>;
  is_active: boolean;
  last_sync_at: string | null;
  created_at: string;
  unprocessed_count: number;
}

interface LogMessage {
  timestamp: string;
  message: string;
  status: string;
}

@customElement('source-config')
export class SourceConfig extends LitElement {
  @state() private sources: DataSource[] = [];
  @state() private selectedType: 'gmail_api' | 'imap' | 'apple_mail' = 'gmail_api';
  
  // IMAP form fields
  @state() private imapName = '';
  @state() private imapHost = '';
  @state() private imapPort = 993;
  @state() private imapUsername = '';
  @state() private imapPassword = '';
  @state() private imapFolder = 'INBOX';

  // Apple Mail form fields
  @state() private appleName = '';
  @state() private applePath = '';

  // Optional "newest N emails" cap for the very first sync of a new source
  @state() private initialSyncLimit = '';

  // Import-history (backfill) modal state
  @state() private backfillSource: DataSource | null = null;
  @state() private backfillMax = '';
  @state() private backfillAnalyze = true;

  // Job progress tracking
  @state() private activeJobId: string | null = null;
  @state() private jobStatus = 'idle'; // idle, running, completed, failed, cancelled
  @state() private progress = 0;
  @state() private statusMsg = '';
  @state() private logs: LogMessage[] = [];

  private ws: WebSocket | null = null;

  static styles = css`
    :host {
      display: flex;
      flex-direction: column;
      height: 100%;
      background-color: var(--bg-app);
      overflow-y: auto;
      padding: 1.5rem;
    }

    header {
      margin-bottom: 1.5rem;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }

    h1 {
      font-size: 1.5rem;
      font-weight: 700;
      color: var(--color-text-light);
    }

    .subtitle {
      font-size: 0.85rem;
      color: var(--color-text-muted);
      margin-top: 0.25rem;
    }

    .grid-container {
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 1.5rem;
      align-items: start;
    }

    .panel {
      background-color: var(--bg-surface);
      border: 1px solid var(--border-color);
      border-radius: var(--radius-lg);
      padding: 1.5rem;
      display: flex;
      flex-direction: column;
      gap: 1.25rem;
    }

    .panel-title {
      font-size: 1rem;
      font-weight: 700;
      color: var(--color-text-light);
      border-bottom: 1px solid var(--border-color);
      padding-bottom: 0.5rem;
    }

    /* Source Cards List */
    .source-list {
      display: flex;
      flex-direction: column;
      gap: 1rem;
    }

    .source-card {
      background-color: var(--bg-app);
      border: 1px solid var(--border-color);
      border-radius: var(--radius-md);
      padding: 1rem;
      display: flex;
      justify-content: space-between;
      align-items: center;
      transition: var(--transition-fast);
    }

    .source-card:hover {
      border-color: var(--color-primary);
    }

    .source-info {
      display: flex;
      flex-direction: column;
      gap: 0.25rem;
    }

    .source-name {
      font-weight: 600;
      font-size: 0.95rem;
      color: var(--color-text-light);
    }

    .source-meta {
      font-size: 0.75rem;
      color: var(--color-text-muted);
    }

    .source-badge {
      font-size: 0.65rem;
      font-weight: 600;
      padding: 2px 6px;
      border-radius: 4px;
      text-transform: uppercase;
      display: inline-block;
      width: fit-content;
    }

    .badge-gmail {
      background-color: rgba(239, 68, 68, 0.1);
      color: #ef4444;
      border: 1px solid rgba(239, 68, 68, 0.2);
    }

    .badge-imap {
      background-color: rgba(59, 130, 246, 0.1);
      color: #3b82f6;
      border: 1px solid rgba(59, 130, 246, 0.2);
    }

    .badge-apple {
      background-color: rgba(16, 185, 129, 0.1);
      color: #10b981;
      border: 1px solid rgba(16, 185, 129, 0.2);
    }

    .source-actions {
      display: flex;
      gap: 0.5rem;
    }

    /* Forms */
    .form-group {
      display: flex;
      flex-direction: column;
      gap: 0.35rem;
    }

    label {
      font-size: 0.75rem;
      font-weight: 600;
      color: var(--color-text);
      text-transform: uppercase;
      letter-spacing: 0.5px;
    }

    input, select {
      background-color: var(--bg-app);
      border: 1px solid var(--border-color);
      color: var(--color-text-light);
      padding: 0.65rem 0.75rem;
      border-radius: var(--radius-sm);
      font-family: inherit;
      font-size: 0.85rem;
    }

    input:focus, select:focus {
      outline: none;
      border-color: var(--color-primary);
    }

    .btn {
      padding: 0.65rem 1.25rem;
      border-radius: var(--radius-sm);
      font-weight: 600;
      font-size: 0.85rem;
      cursor: pointer;
      transition: var(--transition-fast);
      border: none;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 0.5rem;
    }

    .btn-primary {
      background-color: var(--color-primary);
      color: white;
    }

    .btn-primary:hover {
      background-color: var(--color-primary-hover);
      box-shadow: 0 0 12px var(--color-primary-glow);
    }

    .btn-danger {
      background-color: transparent;
      color: var(--color-danger);
      border: 1px solid var(--color-danger);
      padding: 0.4rem 0.75rem;
      font-size: 0.75rem;
    }

    .btn-danger:hover {
      background-color: var(--color-danger);
      color: white;
    }

    .btn-secondary {
      background-color: rgba(255, 255, 255, 0.05);
      color: var(--color-text-light);
      border: 1px solid var(--border-color);
      padding: 0.4rem 0.75rem;
      font-size: 0.75rem;
    }

    .btn-secondary:hover {
      background-color: rgba(255, 255, 255, 0.1);
    }

    /* Google Sign In Special Button */
    .btn-google {
      background-color: white;
      color: #1f2937;
      font-weight: 600;
      border: 1px solid #d1d5db;
    }

    .btn-google:hover {
      background-color: #f9fafb;
      box-shadow: 0 0 10px rgba(0,0,0,0.1);
    }

    .btn-google svg {
      width: 18px;
      height: 18px;
    }

    .empty-state {
      text-align: center;
      color: var(--color-text-muted);
      font-size: 0.85rem;
      padding: 2rem 0;
    }

    /* Job Progress Bar styling */
    .progress-section {
      grid-column: 1 / -1;
      margin-top: 1.5rem;
    }

    .progress-bar-container {
      width: 100%;
      height: 6px;
      background-color: var(--border-color);
      border-radius: 3px;
      overflow: hidden;
      margin-top: 0.5rem;
    }

    .progress-bar-fill {
      height: 100%;
      background-color: var(--color-primary);
      width: 0%;
      transition: width 0.3s ease;
    }

    .log-box {
      background-color: rgba(0, 0, 0, 0.2);
      border: 1px solid var(--border-color);
      border-radius: var(--radius-sm);
      height: 150px;
      overflow-y: auto;
      font-family: monospace;
      font-size: 0.75rem;
      padding: 0.75rem;
      display: flex;
      flex-direction: column;
      gap: 0.25rem;
      color: var(--color-text);
      margin-top: 1rem;
    }

    .log-row.failed { color: var(--color-danger); }
    .log-row.completed { color: var(--color-success); }
    .log-row.cancelled { color: var(--color-warning); }

    /* Unprocessed-emails notice on a source card */
    .unprocessed-note {
      display: flex;
      align-items: center;
      gap: 0.5rem;
      font-size: 0.75rem;
      color: var(--color-warning);
      margin-top: 0.5rem;
    }

    .btn-link {
      background: none;
      border: none;
      color: var(--color-primary);
      font-size: 0.75rem;
      font-weight: 600;
      cursor: pointer;
      padding: 0;
      text-decoration: underline;
      font-family: inherit;
    }

    /* Import-history modal */
    .modal-backdrop {
      position: fixed;
      inset: 0;
      width: 100vw;
      height: 100vh;
      background: rgba(0, 0, 0, 0.6);
      display: flex;
      align-items: center;
      justify-content: center;
      z-index: 100;
    }

    .modal {
      background-color: var(--bg-surface);
      border: 1px solid var(--border-color);
      border-radius: var(--radius-lg);
      padding: 1.5rem;
      width: 90%;
      max-width: 460px;
      display: flex;
      flex-direction: column;
      gap: 1rem;
    }

    .modal-warning {
      background-color: rgba(245, 158, 11, 0.07);
      border: 1px dashed var(--color-warning);
      color: var(--color-warning);
      padding: 0.75rem;
      border-radius: var(--radius-md);
      font-size: 0.8rem;
      line-height: 1.45;
    }

    .checkbox-row {
      display: flex;
      align-items: flex-start;
      gap: 0.6rem;
      font-size: 0.85rem;
      color: var(--color-text-light);
    }

    .checkbox-row input[type='checkbox'] {
      width: 16px;
      height: 16px;
      margin-top: 2px;
      accent-color: var(--color-primary);
    }

    .modal-actions {
      display: flex;
      justify-content: flex-end;
      gap: 0.75rem;
    }

    @media (max-width: 768px) {
      :host {
        padding: 1rem;
        height: auto;
        overflow-y: auto;
      }
      .grid-container {
        grid-template-columns: 1fr;
      }
      header {
        flex-direction: column;
        align-items: flex-start;
        gap: 0.5rem;
      }
    }
  `;

  connectedCallback() {
    super.connectedCallback();
    this.fetchSources();
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    if (this.ws) this.ws.close();
  }

  async fetchSources() {
    try {
      const res = await fetch('/api/v1/sources/');
      if (res.ok) {
        this.sources = await res.json();
      }
    } catch (e) {
      console.error("Failed to load data sources:", e);
    }
  }

  async deleteSource(id: string) {
    if (!confirm("Are you sure you want to delete this ingestion source?")) return;
    try {
      const res = await fetch(`/api/v1/sources/${id}`, { method: 'DELETE' });
      if (res.ok) {
        this.fetchSources();
      }
    } catch (e) {
      console.error("Failed to delete source:", e);
    }
  }

  async syncSource(id: string, body?: { mode: string; max_emails: number | null; analyze: boolean }) {
    try {
      const res = await fetch(`/api/v1/sources/${id}/sync`, {
        method: 'POST',
        ...(body
          ? { headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) }
          : {})
      });
      if (res.ok) {
        const payload = await res.json();
        this.startSyncJobTracking(payload.job_id);
      }
    } catch (e) {
      console.error("Failed to trigger sync:", e);
    }
  }

  private startBackfill() {
    if (!this.backfillSource) return;
    const max = parseInt(this.backfillMax, 10);
    this.syncSource(this.backfillSource.id, {
      mode: 'backfill',
      max_emails: Number.isFinite(max) && max > 0 ? max : null,
      analyze: this.backfillAnalyze
    });
    this.backfillSource = null;
  }

  async cancelActiveJob() {
    if (!this.activeJobId) return;
    try {
      await fetch(`/api/v1/jobs/${this.activeJobId}/cancel`, { method: 'POST' });
      this.statusMsg = 'Cancellation requested — finishing current batch...';
    } catch (e) {
      console.error("Failed to request job cancellation:", e);
    }
  }

  async processUnprocessed(id: string) {
    try {
      const res = await fetch(`/api/v1/sources/${id}/process-unprocessed`, { method: 'POST' });
      if (res.ok) {
        const payload = await res.json();
        if (payload.enqueued > 0) {
          // Analysis runs as a tracked, cancellable batch job like a sync.
          this.startSyncJobTracking(payload.job_id);
        }
        this.fetchSources();
      }
    } catch (e) {
      console.error("Failed to enqueue unprocessed emails:", e);
    }
  }

  private startSyncJobTracking(jobId: string) {
    if (this.ws) this.ws.close();

    this.activeJobId = jobId;
    this.jobStatus = 'running';
    this.progress = 0;
    this.statusMsg = 'Queuing job...';
    this.logs = [];

    const loc = window.location;
    const proto = loc.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = authorizeWsUrl(`${proto}//${loc.host}/ws/jobs/${jobId}`);

    this.ws = new WebSocket(wsUrl);

    this.ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);
        this.progress = data.progress || 0;
        this.jobStatus = data.status || 'running';
        this.statusMsg = data.message || '';

        // Add to log window
        const timestamp = new Date().toLocaleTimeString();
        this.logs = [...this.logs, {
          timestamp,
          message: data.message,
          status: data.status
        }];

        if (this.jobStatus === 'completed' || this.jobStatus === 'failed' || this.jobStatus === 'cancelled') {
          this.ws?.close();
          this.fetchSources(); // Refresh last sync times + unprocessed counts
        }
      } catch (e) {
        console.error("Error reading job status WS:", e);
      }
    };
  }

  async handleIMAPSubmit(e: Event) {
    e.preventDefault();
    
    if (!this.imapName || !this.imapName.trim()) {
      alert("Configuration Name is required.");
      return;
    }
    if (!this.imapHost || !this.imapHost.trim()) {
      alert("IMAP Host Address is required.");
      return;
    }
    if (!this.imapPort) {
      alert("Port is required.");
      return;
    }
    if (!this.imapUsername || !this.imapUsername.trim()) {
      alert("Username (Email) is required.");
      return;
    }
    if (!this.imapPassword || !this.imapPassword.trim()) {
      alert("Password is required.");
      return;
    }

    const payload = {
      name: this.imapName.trim(),
      source_type: 'imap',
      config: {
        host: this.imapHost.trim(),
        port: Number(this.imapPort),
        username: this.imapUsername.trim(),
        folder: (this.imapFolder || 'INBOX').trim(),
        ...this.initialSyncConfig()
      },
      credentials: {
        password: this.imapPassword
      }
    };

    try {
      const res = await fetch('/api/v1/sources/', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      if (res.ok) {
        this.resetIMAPForm();
        this.fetchSources();
      } else {
        const errorData = await res.json().catch(() => ({}));
        const detail = errorData.detail || res.statusText || 'Unknown error';
        alert(`Failed to save IMAP source: ${JSON.stringify(detail)}`);
      }
    } catch (err: any) {
      console.error("Failed to save IMAP configuration:", err);
      alert(`Network error: ${err.message || err}`);
    } finally {
      // Don't retain the plaintext password in component state beyond the request.
      this.imapPassword = '';
    }
  }

  async handleAppleSubmit(e: Event) {
    e.preventDefault();

    if (!this.appleName || !this.appleName.trim()) {
      alert("Configuration Name is required.");
      return;
    }
    if (!this.applePath || !this.applePath.trim()) {
      alert("Mail Directory Absolute Path is required.");
      return;
    }

    const payload = {
      name: this.appleName.trim(),
      source_type: 'apple_mail',
      config: {
        mail_dir: this.applePath.trim(),
        ...this.initialSyncConfig()
      }
    };

    try {
      const res = await fetch('/api/v1/sources/', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(payload)
      });
      if (res.ok) {
        this.resetAppleForm();
        this.fetchSources();
      } else {
        const errorData = await res.json().catch(() => ({}));
        const detail = errorData.detail || res.statusText || 'Unknown error';
        alert(`Failed to save Apple Mail source: ${JSON.stringify(detail)}`);
      }
    } catch (err: any) {
      console.error("Failed to save Apple Mail configuration:", err);
      alert(`Network error: ${err.message || err}`);
    }
  }

  /** Optional config.limit from the "Initial sync size" field (backend defaults to 100). */
  private initialSyncConfig(): Record<string, number> {
    const limit = parseInt(this.initialSyncLimit, 10);
    return Number.isFinite(limit) && limit > 0 ? { limit } : {};
  }

  private resetIMAPForm() {
    this.imapName = '';
    this.imapHost = '';
    this.imapPort = 993;
    this.imapUsername = '';
    this.imapPassword = '';
    this.imapFolder = 'INBOX';
    this.initialSyncLimit = '';
  }

  private resetAppleForm() {
    this.appleName = '';
    this.applePath = '';
    this.initialSyncLimit = '';
  }

  connectGmail() {
    // Redirect to login endpoint to initiate google authorization
    window.location.href = '/api/v1/sources/oauth/google/login';
  }

  render() {
    return html`
      <header>
        <div>
          <h1>Data Ingestion Sources</h1>
          <div class="subtitle">Connect and sync your communication backlogs into the raw data lake</div>
        </div>
      </header>

      <div class="grid-container">
        <!-- Panel 1: Configure Connections -->
        <div class="panel">
          <div class="panel-title">Add New Ingestion Channel</div>
          
          <div class="form-group">
            <label>Connection Protocol / Type</label>
            <select 
              .value=${this.selectedType}
              @change=${(e: Event) => this.selectedType = (e.target as HTMLSelectElement).value as any}
            >
              <option value="gmail_api">Google Gmail API (OAuth2)</option>
              <option value="imap">Secure IMAP Server</option>
              <option value="apple_mail">Local Apple Mail Folder (.emlx)</option>
            </select>
          </div>

          <!-- Gmail API Form -->
          ${this.selectedType === 'gmail_api' 
            ? html`
                <div class="form-group" style="align-items: center; justify-content: center; padding: 1.5rem 0;">
                  <button class="btn btn-google" title="Connect a Gmail account via Google OAuth — read-only inbox access" @click=${this.connectGmail}>
                    <svg viewBox="0 0 48 48">
                      <path fill="#EA4335" d="M24 9.5c3.54 0 6.71 1.22 9.21 3.6l6.85-6.85C35.9 2.38 30.47 0 24 0 14.62 0 6.51 5.38 2.56 13.22l7.98 6.19C12.43 13.72 17.74 9.5 24 9.5z"></path>
                      <path fill="#4285F4" d="M46.5 24c0-1.55-.15-3.24-.47-4.75H24v9.03h12.75c-.53 2.87-2.13 5.31-4.5 6.9l6.98 5.41C43.33 36.56 46.5 30.84 46.5 24z"></path>
                      <path fill="#FBBC05" d="M10.53 28.59c-.48-1.45-.76-2.99-.76-4.59s.27-3.14.76-4.59l-7.98-6.19C.92 16.46 0 20.12 0 24c0 3.88.92 7.54 2.56 10.78l7.97-6.19z"></path>
                      <path fill="#34A853" d="M24 48c6.48 0 11.93-2.13 15.89-5.81l-6.98-5.41c-1.92 1.29-4.38 2.06-8.91 2.06-6.26 0-11.57-4.22-13.46-9.91l-7.98 6.19C6.51 42.62 14.62 48 24 48z"></path>
                    </svg>
                    Sign in with Google
                  </button>
                  <p class="subtitle" style="text-align: center; max-width: 280px; margin-top: 1rem;">
                    Authenticates securely via Google OAuth2. Accesses your inbox as <strong>read-only</strong>.
                  </p>
                </div>
              ` 
            : ''}

          <!-- IMAP Server Form -->
          ${this.selectedType === 'imap' 
            ? html`
                <form @submit=${this.handleIMAPSubmit} style="display: flex; flex-direction: column; gap: 1rem;">
                  <div class="form-group">
                    <label>Configuration Name</label>
                    <input type="text" aria-label="Configuration Name" placeholder="e.g. Work Mailbox" .value=${this.imapName} @input=${(e: InputEvent) => this.imapName = (e.target as HTMLInputElement).value}>
                  </div>
                  <div class="form-group">
                    <label>IMAP Host Address</label>
                    <input type="text" aria-label="IMAP Host Address" placeholder="imap.example.com" .value=${this.imapHost} @input=${(e: InputEvent) => this.imapHost = (e.target as HTMLInputElement).value}>
                  </div>
                  <div class="form-group">
                    <label>Port</label>
                    <input type="number" aria-label="Port" .value=${this.imapPort.toString()} @input=${(e: InputEvent) => this.imapPort = Number((e.target as HTMLInputElement).value)}>
                  </div>
                  <div class="form-group">
                    <label>Username (Email)</label>
                    <input type="email" aria-label="Username (Email)" placeholder="user@example.com" .value=${this.imapUsername} @input=${(e: InputEvent) => this.imapUsername = (e.target as HTMLInputElement).value}>
                  </div>
                  <div class="form-group">
                    <label>Password</label>
                    <input type="password" aria-label="Password" autocomplete="off" placeholder="••••••••••••" .value=${this.imapPassword} @input=${(e: InputEvent) => this.imapPassword = (e.target as HTMLInputElement).value}>
                  </div>
                  <div class="form-group">
                    <label>Folder Path</label>
                    <input type="text" aria-label="Folder Path" placeholder="INBOX" .value=${this.imapFolder} @input=${(e: InputEvent) => this.imapFolder = (e.target as HTMLInputElement).value}>
                  </div>
                  <div class="form-group">
                    <label>Initial Sync Size (newest emails, optional)</label>
                    <input type="number" min="1" aria-label="Initial Sync Size" placeholder="100" .value=${this.initialSyncLimit} @input=${(e: InputEvent) => this.initialSyncLimit = (e.target as HTMLInputElement).value}>
                  </div>
                  <button type="submit" class="btn btn-primary" style="margin-top: 0.5rem;" title="Save this mailbox connection — the password is encrypted at rest">Save IMAP Source</button>
                </form>
              ` 
            : ''}

          <!-- Apple Mail Form -->
          ${this.selectedType === 'apple_mail' 
            ? html`
                <form @submit=${this.handleAppleSubmit} style="display: flex; flex-direction: column; gap: 1rem;">
                  <div class="form-group">
                    <label>Configuration Name</label>
                    <input type="text" placeholder="e.g. Local Apple Mail Backup" .value=${this.appleName} @input=${(e: InputEvent) => this.appleName = (e.target as HTMLInputElement).value}>
                  </div>
                  <div class="form-group">
                    <label>Mail Directory Absolute Path</label>
                    <input type="text" placeholder="/home/user/Library/Mail/V10/..." .value=${this.applePath} @input=${(e: InputEvent) => this.applePath = (e.target as HTMLInputElement).value}>
                  </div>
                  <div class="form-group">
                    <label>Initial Sync Size (newest emails, optional)</label>
                    <input type="number" min="1" aria-label="Initial Sync Size" placeholder="100" .value=${this.initialSyncLimit} @input=${(e: InputEvent) => this.initialSyncLimit = (e.target as HTMLInputElement).value}>
                  </div>
                  <button type="submit" class="btn btn-primary" style="margin-top: 0.5rem;" title="Save this local Apple Mail directory as an ingestion source">Save Local Directory</button>
                </form>
              ` 
            : ''}
        </div>

        <!-- Panel 2: Connected Channels List -->
        <div class="panel">
          <div class="panel-title">Active Data Ingestion Sources</div>
          <div class="source-list">
            ${this.sources.length === 0 
              ? html`<div class="empty-state">No ingestion channels configured. Add a source to start syncing.</div>`
              : this.sources.map(src => html`
                  <div class="source-card">
                    <div class="source-info">
                      <div class="source-name">${src.name}</div>
                      <div class="source-meta" style="margin-top: 0.25rem;">
                        <span class="source-badge badge-${src.source_type === 'gmail_api' ? 'gmail' : src.source_type === 'imap' ? 'imap' : 'apple'}">
                          ${src.source_type.replace('_', ' ')}
                        </span>
                      </div>
                      <div class="source-meta" style="margin-top: 0.5rem;">
                        Last Sync: ${src.last_sync_at ? new Date(src.last_sync_at).toLocaleString() : 'Never'}
                      </div>
                      ${src.unprocessed_count > 0
                        ? html`
                            <div class="unprocessed-note">
                              ${src.unprocessed_count} emails not yet analysed —
                              <button class="btn-link" title="Run the AI pipeline on these imported emails as a tracked, cancellable batch job" @click=${() => this.processUnprocessed(src.id)}>
                                Process now
                              </button>
                            </div>
                          `
                        : ''}
                    </div>
                    <div class="source-actions">
                      <button class="btn btn-secondary" title="Fetch new messages since the last sync (a first-ever sync fetches the newest ${src.config?.limit ?? 100})" @click=${() => this.syncSource(src.id)}>Sync Now</button>
                      <button class="btn btn-secondary" title="Import the entire mailbox history in batches — already-imported emails are skipped, AI analysis is optional" @click=${() => { this.backfillSource = src; this.backfillMax = ''; this.backfillAnalyze = true; }}>
                        Import History…
                      </button>
                      <button class="btn btn-danger" title="Remove this source and its stored credentials (already-ingested emails are kept)" @click=${() => this.deleteSource(src.id)}>Delete</button>
                    </div>
                  </div>
                `)}
          </div>
        </div>

        <!-- Progress Tracking Section -->
        ${this.activeJobId 
          ? html`
              <div class="panel progress-section">
                <div class="panel-title" style="display: flex; justify-content: space-between; align-items: center;">
                  <span>Active Sync Job Tracker</span>
                  <span style="display: inline-flex; align-items: center; gap: 0.75rem;">
                    ${this.jobStatus === 'running'
                      ? html`<button class="btn btn-danger" title="Stop this job — everything already ingested or analysed is kept" @click=${this.cancelActiveJob}>Cancel</button>`
                      : ''}
                    <span style="font-size: 0.8rem; color: ${this.jobStatus === 'failed' ? 'var(--color-danger)' : this.jobStatus === 'cancelled' ? 'var(--color-warning)' : 'var(--color-primary)'}; text-transform: uppercase; font-weight: 600;">
                      ${this.jobStatus}
                    </span>
                  </span>
                </div>
                
                <div style="font-size: 0.85rem; color: var(--color-text-light); margin-top: 0.5rem;">
                  ${this.statusMsg} (${this.progress}%)
                </div>
                
                <div class="progress-bar-container">
                  <div class="progress-bar-fill" style="width: ${this.progress}%;"></div>
                </div>

                <div class="log-box">
                  ${this.logs.map(log => html`
                    <div class="log-row ${log.status}">
                      [${log.timestamp}] ${log.message}
                    </div>
                  `)}
                </div>
              </div>
            `
          : ''}
      </div>

      <!-- Import-history (backfill) modal -->
      ${this.backfillSource
        ? html`
            <div class="modal-backdrop" @click=${() => (this.backfillSource = null)}>
              <div class="modal" role="dialog" aria-label="Import mailbox history" @click=${(e: Event) => e.stopPropagation()}>
                <div class="panel-title">Import History — ${this.backfillSource.name}</div>

                <div class="modal-warning">
                  ⚠ This fetches the <strong>entire mailbox history</strong> in batches.
                  Already-imported emails are skipped automatically. Large mailboxes can
                  take a while; you can cancel at any time and keep what was imported.
                </div>

                <div class="form-group">
                  <label>Max Emails (empty = all)</label>
                  <input
                    type="number"
                    min="1"
                    aria-label="Max emails to import"
                    placeholder="e.g. 1000"
                    .value=${this.backfillMax}
                    @input=${(e: InputEvent) => (this.backfillMax = (e.target as HTMLInputElement).value)}
                  />
                </div>

                <label class="checkbox-row">
                  <input
                    type="checkbox"
                    .checked=${this.backfillAnalyze}
                    @change=${(e: Event) => (this.backfillAnalyze = (e.target as HTMLInputElement).checked)}
                  />
                  <span>
                    Analyse with AI immediately
                    <span class="subtitle" style="display: block;">
                      In online LLM mode every imported email costs embedding/LLM API calls.
                      Uncheck to import only — you can analyse later via "Process now".
                    </span>
                  </span>
                </label>

                <div class="modal-actions">
                  <button class="btn btn-secondary" title="Close without importing anything" @click=${() => (this.backfillSource = null)}>Cancel</button>
                  <button class="btn btn-primary" title="Start the batched history import with the settings above" @click=${this.startBackfill}>Start Import</button>
                </div>
              </div>
            </div>
          `
        : ''}
    `;
  }
}
