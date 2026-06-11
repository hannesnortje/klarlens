import { LitElement, html, css } from 'lit';
import { customElement, property, state } from 'lit/decorators.js';

interface EmailDetailData {
  id: string;
  raw_email_id: string | null;
  thread_id: string;
  subject: string;
  sender: string;
  recipients: Array<{ name: string | null; email: string }>;
  sent_at: string;
  cleaned_body: string;
  category: string | null;
  sender_intent: string | null;
  is_business_opportunity: boolean;
  urgency: number | null;
  summary: string | null;
  suggested_action: string | null;
  confidence: number | null;
  reviewed: boolean;
  created_at: string;
}

@customElement('email-detail')
export class EmailDetail extends LitElement {
  @property({ type: String }) emailId: string | null = null;

  @state() private email: EmailDetailData | null = null;
  @state() private loading = false;

  static styles = css`
    :host {
      position: absolute;
      top: 0;
      right: 0;
      width: 100%;
      height: 100%;
      background-color: var(--bg-sidebar);
      display: flex;
      flex-direction: column;
      z-index: 100;
      animation: slideLeft var(--transition-normal);
    }

    @keyframes slideLeft {
      from { transform: translateX(100%); }
      to { transform: translateX(0); }
    }

    header {
      padding: 1.25rem 1.5rem;
      border-bottom: 1px solid var(--border-color);
      display: flex;
      justify-content: space-between;
      align-items: center;
      background-color: var(--bg-surface);
    }

    .header-actions {
      display: flex;
      align-items: center;
      gap: 0.75rem;
    }

    .btn-close {
      background: none;
      border: none;
      color: var(--color-text-muted);
      cursor: pointer;
      font-size: 1.25rem;
      padding: 0.25rem;
      transition: var(--transition-fast);
      display: flex;
      align-items: center;
      justify-content: center;
    }

    .btn-close:hover {
      color: var(--color-text-light);
    }

    .btn-close svg {
      width: 24px;
      height: 24px;
      fill: none;
      stroke: currentColor;
      stroke-width: 2;
    }

    .btn-review {
      background-color: var(--color-success-bg);
      border: 1px solid rgba(16, 185, 129, 0.4);
      color: var(--color-success);
      padding: 0.5rem 1rem;
      border-radius: var(--radius-sm);
      font-weight: 600;
      cursor: pointer;
      font-size: 0.8rem;
      transition: var(--transition-fast);
    }

    .btn-review:hover {
      background-color: var(--color-success);
      color: var(--bg-app);
    }

    .btn-review.reviewed {
      background-color: rgba(255, 255, 255, 0.05);
      border-color: var(--border-color);
      color: var(--color-text-muted);
    }

    .detail-body {
      flex-grow: 1;
      overflow-y: auto;
      padding: 1.5rem;
      display: flex;
      flex-direction: column;
      gap: 1.5rem;
    }

    /* Meta Info Grid */
    .meta-box {
      background-color: var(--bg-surface);
      border: 1px solid var(--border-color);
      border-radius: var(--radius-md);
      padding: 1rem;
      display: flex;
      flex-direction: column;
      gap: 0.5rem;
      font-size: 0.85rem;
    }

    .meta-row {
      display: flex;
      gap: 0.5rem;
    }

    .meta-label {
      color: var(--color-text-muted);
      width: 80px;
      flex-shrink: 0;
    }

    .meta-value {
      color: var(--color-text-light);
      font-weight: 500;
    }

    /* Triage Evaluation Card */
    .triage-card {
      border: 1px solid var(--border-color);
      border-radius: var(--radius-lg);
      padding: 1.25rem;
      background: linear-gradient(135deg, rgba(99, 102, 241, 0.03) 0%, rgba(6, 182, 212, 0.03) 100%);
      position: relative;
      overflow: hidden;
      display: flex;
      flex-direction: column;
      gap: 1rem;
    }

    .triage-card::before {
      content: '';
      position: absolute;
      top: 0;
      left: 0;
      width: 100%;
      height: 2px;
      background: linear-gradient(90deg, var(--color-primary) 0%, var(--color-secondary) 100%);
    }

    .triage-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
    }

    .triage-title {
      font-size: 0.95rem;
      font-weight: 700;
      letter-spacing: 0.5px;
      text-transform: uppercase;
      color: var(--color-primary);
    }

    .urgency-badge {
      display: flex;
      align-items: center;
      gap: 0.35rem;
      font-size: 0.8rem;
      font-weight: 700;
      padding: 0.25rem 0.65rem;
      border-radius: 20px;
    }

    .urgency-1 { background-color: rgba(255, 255, 255, 0.05); color: var(--color-text-muted); }
    .urgency-2 { background-color: rgba(16, 185, 129, 0.1); color: var(--color-success); }
    .urgency-3 { background-color: rgba(245, 158, 11, 0.1); color: var(--color-warning); }
    .urgency-4 { background-color: rgba(245, 158, 11, 0.1); color: var(--color-warning); }
    .urgency-5 { background-color: rgba(239, 68, 68, 0.1); color: var(--color-danger); }

    .triage-item {
      display: flex;
      flex-direction: column;
      gap: 0.35rem;
    }

    .triage-label {
      font-size: 0.75rem;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.5px;
      color: var(--color-text-muted);
    }

    .triage-value {
      font-size: 0.875rem;
      color: var(--color-text-light);
      line-height: 1.4;
    }

    .triage-value.action {
      background-color: rgba(255, 255, 255, 0.02);
      border: 1px dashed var(--border-color);
      border-radius: var(--radius-sm);
      padding: 0.65rem;
      color: var(--color-secondary);
      font-weight: 500;
    }

    /* Email Body Section */
    .body-section {
      display: flex;
      flex-direction: column;
      gap: 0.75rem;
      border-top: 1px solid var(--border-color);
      padding-top: 1.5rem;
    }

    .body-title {
      font-size: 0.85rem;
      font-weight: 700;
      text-transform: uppercase;
      color: var(--color-text-muted);
      letter-spacing: 0.5px;
    }

    .body-content {
      font-size: 0.9rem;
      color: var(--color-text);
      line-height: 1.6;
      white-space: pre-wrap;
      background-color: rgba(0, 0, 0, 0.15);
      border-radius: var(--radius-md);
      padding: 1rem;
      border: 1px solid rgba(255, 255, 255, 0.01);
    }

    /* Loader */
    .loader {
      display: flex;
      flex-direction: column;
      justify-content: center;
      align-items: center;
      height: 100%;
      color: var(--color-text-muted);
      font-size: 0.85rem;
      gap: 1rem;
    }

    .spinner {
      width: 24px;
      height: 24px;
      border: 2.5px solid var(--border-color);
      border-top-color: var(--color-primary);
      border-radius: 50%;
      animation: spin 0.8s linear infinite;
    }

    @keyframes spin {
      to { transform: rotate(360deg); }
    }
  `;

  updated(changedProperties: Map<string, any>) {
    if (changedProperties.has('emailId') && this.emailId) {
      this.fetchEmailDetail();
    }
  }

  async fetchEmailDetail() {
    if (!this.emailId) return;
    this.loading = true;
    try {
      const response = await fetch(`/api/v1/emails/${this.emailId}`);
      if (response.ok) {
        this.email = await response.json();
      }
    } catch (e) {
      console.error("Failed to fetch email detail:", e);
    } finally {
      this.loading = false;
    }
  }

  private async toggleReviewed() {
    if (!this.email) return;
    const newStatus = !this.email.reviewed;
    try {
      const response = await fetch(`/api/v1/emails/${this.email.id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ reviewed: newStatus })
      });
      if (response.ok) {
        this.email = { ...this.email, reviewed: newStatus };
        // Dispatch refresh event to update parent list view
        this.dispatchEvent(new CustomEvent('inbox-refresh', { bubbles: true, composed: true }));
      }
    } catch (e) {
      console.error("Failed to update reviewed status:", e);
    }
  }

  private closeDetail() {
    this.dispatchEvent(new CustomEvent('close-detail', { bubbles: true, composed: true }));
  }

  render() {
    if (this.loading) {
      return html`
        <div class="loader">
          <div class="spinner"></div>
          Evaluating credentials and re-hydrating tokens...
        </div>
      `;
    }

    if (!this.email) {
      return html`<div class="loader">Select an email to view.</div>`;
    }

    return html`
      <header>
        <button class="btn-close" title="Close email detail" aria-label="Close email detail" @click=${this.closeDetail}>
          <svg viewBox="0 0 24 24" aria-hidden="true">
            <line x1="18" y1="6" x2="6" y2="18"></line>
            <line x1="6" y1="6" x2="18" y2="18"></line>
          </svg>
        </button>

        <div class="header-actions">
          <button
            class="btn-review ${this.email.reviewed ? 'reviewed' : ''}"
            title="Toggle whether this opportunity counts as handled — reviewed emails move to the Reviewed Archive"
            @click=${this.toggleReviewed}
          >
            ${this.email.reviewed ? 'Reopen Opportunity' : 'Mark as Reviewed'}
          </button>
        </div>
      </header>

      <div class="detail-body">
        <!-- Metadata block -->
        <div class="meta-box">
          <div class="meta-row">
            <span class="meta-label">From:</span>
            <span class="meta-value">${this.email.sender}</span>
          </div>
          <div class="meta-row">
            <span class="meta-label">Subject:</span>
            <span class="meta-value" style="font-weight: 600;">${this.email.subject}</span>
          </div>
          <div class="meta-row">
            <span class="meta-label">Date:</span>
            <span class="meta-value">${new Date(this.email.sent_at).toLocaleString()}</span>
          </div>
        </div>

        <!-- AI classification details (PII re-hydrated) -->
        <div class="triage-card">
          <div class="triage-header">
            <span class="triage-title">Gemini Triage Intelligence</span>
            <span class="urgency-badge urgency-${this.email.urgency || 1}">
              Urgency ${this.email.urgency || 1}/5
            </span>
          </div>

          <div class="triage-item">
            <span class="triage-label">Category Classification</span>
            <span class="triage-value" style="font-weight:600; color:var(--color-secondary);">
              ${this.email.category || 'Unclassified'} (Confidence: ${((this.email.confidence || 0) * 100).toFixed(0)}%)
            </span>
          </div>

          <div class="triage-item">
            <span class="triage-label">One-Line Summary</span>
            <span class="triage-value" style="font-style: italic;">
              "${this.email.summary || 'None'}"
            </span>
          </div>

          <div class="triage-item">
            <span class="triage-label">Sender Intent</span>
            <span class="triage-value">${this.email.sender_intent || 'None'}</span>
          </div>

          <div class="triage-item">
            <span class="triage-label">Suggested Opportunity Action</span>
            <span class="triage-value action">${this.email.suggested_action || 'None'}</span>
          </div>
        </div>

        <!-- Cleaned mail body content -->
        <div class="body-section">
          <span class="body-title">Cleaned Message Body</span>
          <div class="body-content">${this.email.cleaned_body}</div>
        </div>
      </div>
    `;
  }
}
