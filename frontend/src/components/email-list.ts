import { LitElement, html, css } from 'lit';
import { customElement, property, state } from 'lit/decorators.js';
import './opportunity-metrics';
import './data-chat';
import './email-detail';

interface EmailSummary {
  id: string;
  thread_id: string;
  subject: string;
  sender: string;
  sent_at: string;
  category: string | null;
  is_business_opportunity: boolean;
  urgency: number | null;
  summary: string | null;
  reviewed: boolean;
}

@customElement('email-list')
export class EmailList extends LitElement {
  @property({ type: String }) selectedId: string | null = null;
  
  @state() private emails: EmailSummary[] = [];
  @state() private filterOpportunity: boolean | null = true; // Default to opportunities only
  @state() private filterReviewed: boolean | null = false;    // Default to unreviewed
  @state() private loading = false;
  @state() private error: string | null = null;

  static styles = css`
    :host {
      display: flex;
      flex-direction: column;
      height: 100%;
      background-color: var(--bg-app);
      /* Page scrolls on short windows; tall windows fit and show no scrollbar */
      overflow-y: auto;
      overflow-x: hidden;
      padding: 1.5rem;
    }

    .main-layout {
      display: flex;
      flex-direction: row;
      gap: 1.5rem;
      flex-grow: 1;
      overflow: hidden;
      /* Never squeezed below a usable height by the metrics block —
         beyond this the page scrolls instead */
      min-height: 480px;
      margin-top: 1rem;
    }

    .left-col {
      flex: 1.2;
      display: flex;
      flex-direction: column;
      overflow: hidden;
      height: 100%;
    }

    .right-col {
      flex: 0.8;
      display: flex;
      flex-direction: column;
      overflow: hidden;
      height: 100%;
      background-color: var(--bg-sidebar);
      border: 1px solid var(--border-color);
      border-radius: var(--radius-lg);
      position: relative;
    }

    header {
      display: flex;
      justify-content: space-between;
      align-items: center;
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

    /* Filter Controls */
    .filter-bar {
      display: flex;
      gap: 0.75rem;
      margin-bottom: 1.25rem;
      align-items: center;
    }

    .filter-btn {
      background: none;
      border: 1px solid var(--border-color);
      color: var(--color-text-muted);
      padding: 0.5rem 0.85rem;
      border-radius: var(--radius-sm);
      font-size: 0.8rem;
      font-weight: 600;
      cursor: pointer;
      transition: var(--transition-fast);
    }

    .filter-btn:hover {
      border-color: var(--border-color-hover);
      color: var(--color-text);
      background-color: var(--bg-surface-hover);
    }

    .filter-btn.active {
      background-color: var(--color-primary-glow);
      border-color: var(--color-primary);
      color: var(--color-text-light);
    }

    /* Email List Grid */
    .list-container {
      display: flex;
      flex-direction: column;
      gap: 0.75rem;
      flex-grow: 1;
      overflow-y: auto;
      padding-right: 0.5rem;
    }

    .email-card {
      background-color: var(--bg-surface);
      border: 1px solid var(--border-color);
      border-radius: var(--radius-md);
      padding: 1rem;
      cursor: pointer;
      transition: var(--transition-normal);
      display: grid;
      grid-template-columns: auto 1fr auto;
      gap: 1rem;
      align-items: center;
      position: relative;
      /* button reset */
      width: 100%;
      font-family: inherit;
      color: inherit;
      text-align: left;
    }

    .email-card:focus-visible,
    .filter-btn:focus-visible,
    .btn-sync:focus-visible,
    .btn-retry:focus-visible {
      outline: 2px solid var(--color-primary);
      outline-offset: 2px;
    }

    .error-banner {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 1rem;
      background-color: var(--color-danger-glow, rgba(239, 68, 68, 0.1));
      color: var(--color-danger);
      border: 1px solid var(--color-danger);
      border-radius: var(--radius-md);
      padding: 0.75rem 1rem;
      font-size: 0.85rem;
      margin-bottom: 1rem;
    }

    .btn-retry {
      background: var(--color-danger);
      color: #fff;
      border: none;
      border-radius: var(--radius-sm);
      padding: 0.4rem 0.85rem;
      font-size: 0.8rem;
      font-weight: 600;
      cursor: pointer;
      font-family: inherit;
    }

    .email-card:hover {
      border-color: var(--border-color-hover);
      background-color: var(--bg-surface-hover);
      transform: translateY(-1px);
    }

    .email-card.selected {
      border-color: var(--color-primary);
      background-color: rgba(99, 102, 241, 0.05);
      box-shadow: var(--shadow-sm);
    }

    /* Glow Indicator for Urgency */
    .urgency-indicator {
      width: 4px;
      height: 80%;
      border-radius: 2px;
      background-color: var(--color-text-muted);
      position: absolute;
      left: 0;
      top: 10%;
    }

    .urgency-1 .urgency-indicator { background-color: var(--color-text-muted); }
    .urgency-2 .urgency-indicator { background-color: var(--color-success); }
    .urgency-3 .urgency-indicator { background-color: var(--color-warning); }
    .urgency-4 .urgency-indicator { background-color: var(--color-warning); }
    .urgency-5 .urgency-indicator { 
      background-color: var(--color-danger); 
      box-shadow: 0 0 6px var(--color-danger);
    }

    .email-body {
      display: flex;
      flex-direction: column;
      gap: 0.35rem;
      min-width: 0; /* Ensures text-overflow ellipsis works inside flex */
    }

    .email-meta {
      display: flex;
      align-items: center;
      gap: 0.5rem;
      font-size: 0.75rem;
    }

    .sender {
      font-weight: 600;
      color: var(--color-text-light);
    }

    .date {
      color: var(--color-text-muted);
    }

    .subject {
      font-size: 0.875rem;
      font-weight: 500;
      color: var(--color-text-light);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }

    .summary {
      font-size: 0.8rem;
      color: var(--color-text-muted);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }

    /* Badges */
    .badges {
      display: flex;
      flex-direction: column;
      align-items: flex-end;
      gap: 0.5rem;
    }

    .badge {
      font-size: 0.65rem;
      font-weight: 700;
      text-transform: uppercase;
      padding: 3px 8px;
      border-radius: 4px;
      letter-spacing: 0.5px;
    }

    .badge-opportunity {
      background-color: var(--color-secondary-glow);
      color: var(--color-secondary);
      border: 1px solid rgba(6, 182, 212, 0.2);
    }

    .badge-category {
      background-color: rgba(255, 255, 255, 0.05);
      color: var(--color-text-muted);
      border: 1px solid var(--border-color);
      font-size: 0.6rem;
    }

    .badge-reviewed {
      background-color: rgba(255, 255, 255, 0.02);
      color: var(--color-text-muted);
      text-decoration: line-through;
    }

    /* Empty state */
    .empty-state {
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 1rem;
      flex-grow: 1;
      color: var(--color-text-muted);
      text-align: center;
      padding: 4rem 2rem;
    }

    .empty-state svg {
      width: 48px;
      height: 48px;
      stroke: var(--color-text-muted);
      fill: none;
      stroke-width: 1.5;
    }

    .btn-sync {
      background-color: var(--color-primary);
      border: none;
      color: var(--color-text-light);
      padding: 0.65rem 1.25rem;
      font-weight: 600;
      border-radius: var(--radius-sm);
      cursor: pointer;
      font-size: 0.85rem;
      transition: var(--transition-fast);
    }

    .btn-sync:hover {
      opacity: 0.9;
      transform: translateY(-1px);
    }

    /* Loading indicator */
    .loader {
      display: flex;
      justify-content: center;
      align-items: center;
      height: 200px;
      color: var(--color-text-muted);
      font-size: 0.85rem;
      gap: 0.5rem;
    }

    .spinner {
      width: 18px;
      height: 18px;
      border: 2px solid var(--border-color);
      border-top-color: var(--color-primary);
      border-radius: 50%;
      animation: spin 0.8s linear infinite;
    }

    @keyframes spin {
      to { transform: rotate(360deg); }
    }

    @media (max-width: 768px) {
      :host {
        padding: 1rem;
        height: auto;
        overflow-y: auto;
        overflow-x: hidden;
      }
      .main-layout {
        flex-direction: column;
        overflow: visible;
        height: auto;
      }
      .left-col, .right-col {
        flex: none;
        width: 100%;
        height: auto;
        overflow: visible;
      }
      .right-col {
        min-height: 400px;
      }
      header {
        flex-direction: column;
        align-items: flex-start;
        gap: 1rem;
      }
      .filter-bar {
        flex-wrap: wrap;
        gap: 0.5rem;
      }
    }
  `;

  connectedCallback() {
    super.connectedCallback();
    this.fetchEmails();
    // Listen for custom refreshes triggered by websockets
    window.addEventListener('inbox-refresh', () => this.fetchEmails());
  }

  updated(changedProperties: Map<string, any>) {
    // Re-fetch if selectedId changes or is cleared to refresh reviewed states
    if (changedProperties.has('selectedId') && changedProperties.get('selectedId') !== this.selectedId) {
      this.fetchEmails();
    }
  }

  async fetchEmails() {
    this.loading = true;
    this.error = null;
    try {
      let url = '/api/v1/emails/?limit=50';
      if (this.filterOpportunity !== null) {
        url += `&is_opportunity=${this.filterOpportunity}`;
      }
      if (this.filterReviewed !== null) {
        url += `&reviewed=${this.filterReviewed}`;
      }

      const response = await fetch(url);
      if (!response.ok) {
        throw new Error(`Request failed (${response.status})`);
      }
      this.emails = await response.json();
    } catch (e) {
      console.error('Failed to fetch emails:', e);
      this.error = 'Could not load the inbox. Check your connection and try again.';
    } finally {
      this.loading = false;
    }
  }

  private setOpportunityFilter(val: boolean | null) {
    this.filterOpportunity = val;
    this.fetchEmails();
  }

  private setReviewedFilter(val: boolean | null) {
    this.filterReviewed = val;
    this.fetchEmails();
  }

  private selectEmail(id: string) {
    this.dispatchEvent(new CustomEvent('email-selected', {
      detail: { id },
      bubbles: true,
      composed: true
    }));
  }

  private triggerSync() {
    this.dispatchEvent(new CustomEvent('trigger-sync', {
      bubbles: true,
      composed: true
    }));
  }

  private handleCloseDetail() {
    this.dispatchEvent(new CustomEvent('close-detail', {
      bubbles: true,
      composed: true
    }));
  }

  private formatSenderName(sender: string): string {
    const match = sender.match(/^([^<]+)/);
    return match ? match[1].trim().replace(/"/g, '') : sender;
  }

  private formatTime(isoStr: string): string {
    const date = new Date(isoStr);
    const now = new Date();
    
    // Check if today
    if (date.toDateString() === now.toDateString()) {
      return date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
    }
    
    // Otherwise show date
    return date.toLocaleDateString([], { month: 'short', day: 'numeric' });
  }

  render() {
    return html`
      <header>
        <div>
          <h1>Triage Inbox</h1>
          <div class="subtitle">AI classification running sovereignty checks</div>
        </div>
        ${this.emails.length > 0 ? html`
          <button class="btn-sync" title="Queue an ingestion job that fetches and AI-triages backlog emails" @click=${this.triggerSync}>Run Backlog Sync</button>
        ` : ''}
      </header>

      ${this.emails.length > 0 ? html`<opportunity-metrics></opportunity-metrics>` : ''}

      <div class="main-layout">
        <div class="left-col">
          <div class="filter-bar">
            <button
              class="filter-btn ${this.filterOpportunity === true ? 'active' : ''}"
              title="Show only emails the AI flagged as business opportunities"
              @click=${() => this.setOpportunityFilter(true)}
            >
              Project Opportunities
            </button>
            <button
              class="filter-btn ${this.filterOpportunity === null ? 'active' : ''}"
              title="Show every triaged email, opportunities and otherwise"
              @click=${() => this.setOpportunityFilter(null)}
            >
              All Inbox
            </button>
            
            <div style="width: 1px; height: 16px; background-color: var(--border-color); margin: 0 0.25rem;"></div>

            <button
              class="filter-btn ${this.filterReviewed === false ? 'active' : ''}"
              title="Show emails still awaiting your review"
              @click=${() => this.setReviewedFilter(false)}
            >
              Unreviewed
            </button>
            <button
              class="filter-btn ${this.filterReviewed === true ? 'active' : ''}"
              title="Show emails you have already marked as reviewed"
              @click=${() => this.setReviewedFilter(true)}
            >
              Reviewed Archive
            </button>
          </div>

          ${this.error
            ? html`<div class="error-banner" role="alert">
                <span>${this.error}</span>
                <button class="btn-retry" title="Try loading the email list again" @click=${() => this.fetchEmails()}>Retry</button>
              </div>`
            : ''}

          ${this.loading
            ? html`<div class="loader" role="status" aria-live="polite"><div class="spinner"></div>Loading classified inbox…</div>`
            : this.error
              ? ''
              : this.emails.length === 0
              ? html`
                  <div class="empty-state">
                    <svg viewBox="0 0 24 24">
                      <rect x="3" y="4" width="18" height="16" rx="2" ry="2"></rect>
                      <polyline points="3,6 12,13 21,6"></polyline>
                    </svg>
                    <div>
                      <h3>No emails matching your filters</h3>
                      <p class="subtitle" style="margin-top: 0.5rem; margin-bottom: 1.5rem;">
                        Run a backlog ingestion to pull new opportunities.
                      </p>
                      <button class="btn-sync" title="Queue an ingestion job that fetches and AI-triages backlog emails" @click=${this.triggerSync}>Trigger Ingestion Job</button>
                    </div>
                  </div>
                `
              : html`
                  <div class="list-container">
                    ${this.emails.map(email => html`
                      <button
                        type="button"
                        class="email-card urgency-${email.urgency || 1} ${this.selectedId === email.id ? 'selected' : ''}"
                        aria-pressed=${this.selectedId === email.id ? 'true' : 'false'}
                        aria-label=${`Email from ${this.formatSenderName(email.sender)}: ${email.subject}. Urgency ${email.urgency || 1} of 5.`}
                        @click=${() => this.selectEmail(email.id)}
                      >
                        <div class="urgency-indicator" aria-hidden="true"></div>

                        <div class="email-body">
                          <div class="email-meta">
                            <span class="sender">${this.formatSenderName(email.sender)}</span>
                            <span class="date">• ${this.formatTime(email.sent_at)}</span>
                          </div>
                          <div class="subject">${email.subject}</div>
                          <div class="summary">${email.summary || 'Click to view evaluation details...'}</div>
                        </div>

                        <div class="badges">
                          ${email.is_business_opportunity 
                            ? html`<span class="badge badge-opportunity">Opportunity</span>` 
                            : ''}
                          ${email.category 
                            ? html`<span class="badge badge-category">${email.category}</span>` 
                            : ''}
                          ${email.reviewed 
                            ? html`<span class="badge badge-reviewed">Reviewed</span>` 
                            : ''}
                        </div>
                      </button>
                    `)}
                  </div>
                `}
        </div>

        <div class="right-col">
          ${this.selectedId 
            ? html`
                <email-detail 
                  .emailId=${this.selectedId} 
                  @close-detail=${this.handleCloseDetail}
                ></email-detail>
              `
            : html`<data-chat></data-chat>`}
        </div>
      </div>
    `;
  }
}
