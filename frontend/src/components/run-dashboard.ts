import { LitElement, html, css } from 'lit';
import { customElement, state } from 'lit/decorators.js';
import { authorizeWsUrl } from '../auth';

interface LogMessage {
  timestamp: string;
  message: string;
  status: string;
}

@customElement('run-dashboard')
export class RunDashboard extends LitElement {
  @state() private limit = 10;
  @state() private imapHost = '';
  @state() private imapPort = 993;
  @state() private username = '';
  @state() private password = '';

  @state() private jobStatus = 'idle'; // idle, running, completed, failed
  @state() private progress = 0;
  @state() private statusMsg = 'System ready for backlog run.';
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

    .dashboard-container {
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

    input {
      background-color: var(--bg-app);
      border: 1px solid var(--border-color);
      color: var(--color-text-light);
      padding: 0.65rem 0.75rem;
      border-radius: var(--radius-sm);
      font-family: inherit;
      font-size: 0.85rem;
      /* inputs' intrinsic width must not force the panel wider than the screen */
      min-width: 0;
      width: 100%;
      box-sizing: border-box;
    }

    input:focus {
      outline: none;
      border-color: var(--color-primary);
    }

    .btn-submit {
      background-color: var(--color-primary);
      border: none;
      color: var(--color-text-light);
      padding: 0.75rem;
      font-weight: 600;
      border-radius: var(--radius-sm);
      cursor: pointer;
      font-size: 0.85rem;
      transition: var(--transition-fast);
      margin-top: 0.5rem;
    }

    .btn-submit:hover:not(:disabled) {
      opacity: 0.9;
    }

    .btn-submit:disabled {
      background-color: var(--border-color);
      color: var(--color-text-muted);
      cursor: not-allowed;
    }

    /* Simulation Alert Alert Banner */
    .banner {
      background-color: rgba(6, 182, 212, 0.05);
      border: 1px dashed var(--color-secondary);
      color: var(--color-secondary);
      padding: 0.75rem;
      border-radius: var(--radius-md);
      font-size: 0.8rem;
      line-height: 1.4;
    }

    /* Progress Display Panel */
    .progress-bar-container {
      width: 100%;
      height: 12px;
      background-color: var(--bg-app);
      border-radius: 6px;
      overflow: hidden;
      border: 1px solid var(--border-color);
    }

    .progress-bar {
      height: 100%;
      background: linear-gradient(90deg, var(--color-primary) 0%, var(--color-secondary) 100%);
      transition: width 0.3s ease;
      width: 0%;
    }

    .progress-stats {
      display: flex;
      justify-content: space-between;
      align-items: center;
      font-size: 0.85rem;
      font-weight: 600;
    }

    .progress-msg {
      font-size: 0.8rem;
      color: var(--color-text-muted);
    }

    /* Scrolling console log */
    .console-log {
      background-color: #050608;
      border: 1px solid var(--border-color);
      border-radius: var(--radius-md);
      padding: 0.75rem;
      font-family: 'Courier New', Courier, monospace;
      font-size: 0.75rem;
      height: 220px;
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 0.35rem;
    }

    .log-line {
      display: grid;
      grid-template-columns: 80px 100px 1fr;
      gap: 0.5rem;
    }

    .log-time {
      color: #586069;
    }

    .log-status {
      font-weight: 600;
    }

    .log-status.running { color: var(--color-primary); }
    .log-status.completed { color: var(--color-success); }
    .log-status.failed { color: var(--color-danger); }
    .log-status.started { color: var(--color-secondary); }

    .log-msg {
      color: #e1e4e8;
    }

    @media (max-width: 768px) {
      :host {
        padding: 1rem;
        height: auto;
        overflow-y: auto;
      }
      .dashboard-container {
        grid-template-columns: 1fr;
      }
      header {
        flex-direction: column;
        align-items: flex-start;
        gap: 0.5rem;
      }
    }
  `;

  disconnectedCallback() {
    super.disconnectedCallback();
    if (this.ws) this.ws.close();
  }

  private async handleTriggerJob(e: Event) {
    e.preventDefault();
    if (this.jobStatus === 'running') return;

    this.jobStatus = 'running';
    this.progress = 0;
    this.statusMsg = 'Sending sync request to backend...';
    this.logs = [];
    this.addLogLine('started', 'Sync job requested');

    try {
      const response = await fetch('/api/v1/jobs/ingest', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          limit: this.limit,
          imap_host: this.imapHost || null,
          imap_port: this.imapPort || null,
          username: this.username || null,
          password: this.password || null
        })
      });

      if (response.ok) {
        const result = await response.json();
        this.addLogLine('started', `Backlog Job queued (Job ID: ${result.job_id})`);
        
        // Connect to WS progress topic
        this.connectJobWebSocket(result.job_id);
      } else {
        const error = await response.json();
        this.jobStatus = 'failed';
        this.statusMsg = `Failed to queue job: ${error.detail}`;
        this.addLogLine('failed', this.statusMsg);
      }
    } catch (err) {
      this.jobStatus = 'failed';
      this.statusMsg = `Connection error: ${err}`;
      this.addLogLine('failed', this.statusMsg);
    }
  }

  private connectJobWebSocket(jobId: string) {
    if (this.ws) this.ws.close();

    const loc = window.location;
    const proto = loc.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = authorizeWsUrl(`${proto}//${loc.host}/ws/jobs/${jobId}`);

    this.ws = new WebSocket(wsUrl);

    this.ws.onmessage = (event) => {
      try {
        const payload = JSON.parse(event.data);
        this.progress = payload.progress;
        this.statusMsg = payload.message;
        this.jobStatus = payload.status;
        this.addLogLine(payload.status, payload.message);

        if (payload.status === 'completed' || payload.status === 'failed') {
          this.ws?.close();
        }
      } catch (e) {
        console.error("Error reading WS job progress payload:", e);
      }
    };

    this.ws.onerror = () => {
      this.addLogLine('failed', 'WebSocket progress channel encountered error');
    };
  }

  private addLogLine(status: string, message: string) {
    const time = new Date().toLocaleTimeString([], { hour12: false });
    this.logs = [...this.logs, { timestamp: time, message, status }];
    // Autoscroll console container
    setTimeout(() => {
      const consoleContainer = this.shadowRoot?.querySelector('.console-log');
      if (consoleContainer) {
        consoleContainer.scrollTop = consoleContainer.scrollHeight;
      }
    }, 50);
  }

  render() {
    const isRunning = this.jobStatus === 'running';

    return html`
      <header>
        <h1>Backlog Sync</h1>
        <div class="subtitle">Run email backlog triage or connect standard IMAP boxes</div>
      </header>

      <div class="dashboard-container">
        <!-- Ingestion config parameters -->
        <form class="panel" @submit=${this.handleTriggerJob}>
          <span class="panel-title">Backlog Sync Configuration</span>

          <div class="banner">
            💡 <strong>Simulated Demo Mode:</strong> Leave the IMAP parameters empty or set to defaults to run a simulated backlog run (processes 10 local sample emails, showing a real-time progress bar).
          </div>

          <div style="display:grid; grid-template-columns: minmax(0,1fr) minmax(0,1fr); gap:1rem;">
            <div class="form-group">
              <label>Triage Size Limit</label>
              <input 
                type="number" 
                .value=${this.limit}
                @input=${(e: any) => this.limit = parseInt(e.target.value)}
                ?disabled=${isRunning}
              />
            </div>
            <div class="form-group">
              <label>IMAP Port</label>
              <input 
                type="number" 
                .value=${this.imapPort}
                @input=${(e: any) => this.imapPort = parseInt(e.target.value)}
                ?disabled=${isRunning}
              />
            </div>
          </div>

          <div class="form-group">
            <label>IMAP Server Host</label>
            <input 
              type="text" 
              placeholder="e.g. imap.gmail.com" 
              .value=${this.imapHost}
              @input=${(e: any) => this.imapHost = e.target.value}
              ?disabled=${isRunning}
            />
          </div>

          <div class="form-group">
            <label>Username / Email</label>
            <input 
              type="text" 
              placeholder="e.g. address@example.com" 
              .value=${this.username}
              @input=${(e: any) => this.username = e.target.value}
              ?disabled=${isRunning}
            />
          </div>

          <div class="form-group">
            <label>Password / App Password</label>
            <input 
              type="password" 
              placeholder="App token password" 
              .value=${this.password}
              @input=${(e: any) => this.password = e.target.value}
              ?disabled=${isRunning}
            />
          </div>

          <button
            type="submit"
            class="btn-submit"
            title="Queue a backlog sync with the settings above — leave IMAP fields empty for a simulated demo run"
            ?disabled=${isRunning}
          >
            ${isRunning ? 'Triage Running...' : 'Start Triage Backlog Sync'}
          </button>
        </form>

        <!-- Live task output display panel -->
        <div class="panel">
          <span class="panel-title">Triage Job Console</span>

          <div class="progress-stats">
            <span>Job Status: <span style="text-transform:uppercase; color: ${this.jobStatus === 'completed' ? 'var(--color-success)' : this.jobStatus === 'failed' ? 'var(--color-danger)' : 'var(--color-secondary)'};">${this.jobStatus}</span></span>
            <span>${this.progress}%</span>
          </div>

          <div class="progress-bar-container">
            <div class="progress-bar" style="width: ${this.progress}%"></div>
          </div>

          <div class="progress-msg">${this.statusMsg}</div>

          <div class="console-log">
            ${this.logs.length === 0 
              ? html`<div style="color:#586069;">Console idle. Trigger a sync job to view live pipeline logs...</div>`
              : this.logs.map(log => html`
                  <div class="log-line">
                    <span class="log-time">[${log.timestamp}]</span>
                    <span class="log-status ${log.status}">${log.status.toUpperCase()}</span>
                    <span class="log-msg">${log.message}</span>
                  </div>
                `)
            }
          </div>
        </div>
      </div>
    `;
  }
}
