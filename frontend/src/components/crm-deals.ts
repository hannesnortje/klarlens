import { LitElement, html, css } from 'lit';
import { customElement, state } from 'lit/decorators.js';

interface CRMDealSummary {
  id: string;
  title: string;
  company: string;
  contact_name: string | null;
  deal_value: number | null;
  deal_stage: string | null;
  category: string | null;
  is_business_opportunity: boolean;
  urgency: number | null;
  summary: string | null;
  reviewed: boolean;
  created_at: string;
}

interface CRMDealDetail extends CRMDealSummary {
  notes: string;
  sender_intent: string | null;
  suggested_action: string | null;
  confidence: number | null;
}

interface CRMMetrics {
  total_deals: number;
  total_value: number;
  total_opportunities: number;
  opportunity_value: number;
  average_urgency: number;
}

@customElement('crm-deals')
export class CRMDeals extends LitElement {
  @state() private deals: CRMDealSummary[] = [];
  @state() private selectedId: string | null = null;
  @state() private selectedDeal: CRMDealDetail | null = null;
  @state() private metrics: CRMMetrics | null = null;
  @state() private loading = false;
  @state() private detailLoading = false;
  @state() private error: string | null = null;
  @state() private filterOpportunity: boolean | null = null; // Default to all CRM deals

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
      color: var(--color-text);
      font-family: 'Outfit', sans-serif;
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
      margin: 0;
    }

    .subtitle {
      font-size: 0.85rem;
      color: var(--color-text-muted);
      margin-top: 0.25rem;
    }

    .btn-sync {
      background-color: var(--color-secondary);
      border: none;
      color: var(--bg-app);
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

    /* Metrics Grid */
    .metrics-grid {
      display: grid;
      grid-template-columns: repeat(4, 1fr);
      gap: 1rem;
      margin-bottom: 1.5rem;
    }

    .metric-card {
      background: rgba(255, 255, 255, 0.02);
      border: 1px solid var(--border-color);
      border-radius: var(--radius-md);
      padding: 1.25rem;
      backdrop-filter: blur(12px);
      transition: var(--transition-normal);
    }

    .metric-card:hover {
      border-color: var(--border-color-hover);
      background: rgba(255, 255, 255, 0.04);
    }

    .metric-title {
      font-size: 0.75rem;
      text-transform: uppercase;
      letter-spacing: 0.5px;
      color: var(--color-text-muted);
      margin-bottom: 0.5rem;
    }

    .metric-value {
      font-size: 1.5rem;
      font-weight: 700;
      color: var(--color-text-light);
    }

    /* Layout Split */
    .main-layout {
      display: flex;
      flex-direction: row;
      gap: 1.5rem;
      flex-grow: 1;
      overflow: hidden;
      /* Never squeezed below a usable height by the metrics block —
         beyond this the page scrolls instead */
      min-height: 480px;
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
      /* border + padding count into the 100% mobile width instead of overflowing it */
      box-sizing: border-box;
      background-color: var(--bg-sidebar);
      border: 1px solid var(--border-color);
      border-radius: var(--radius-lg);
      padding: 1.5rem;
      position: relative;
    }

    /* Filters */
    .filter-bar {
      display: flex;
      gap: 0.75rem;
      margin-bottom: 1rem;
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
      background-color: var(--color-secondary-glow);
      border-color: var(--color-secondary);
      color: var(--color-text-light);
    }

    /* List */
    .list-container {
      display: flex;
      flex-direction: column;
      gap: 0.75rem;
      flex-grow: 1;
      overflow-y: auto;
      padding-right: 0.5rem;
    }

    .deal-card {
      background-color: var(--bg-surface);
      border: 1px solid var(--border-color);
      border-radius: var(--radius-md);
      padding: 1rem;
      cursor: pointer;
      transition: var(--transition-normal);
      display: flex;
      justify-content: space-between;
      align-items: center;
      position: relative;
      /* button reset */
      width: 100%;
      font-family: inherit;
      color: inherit;
      text-align: left;
    }

    .deal-card:hover {
      border-color: var(--border-color-hover);
      background-color: var(--bg-surface-hover);
      transform: translateY(-1px);
    }

    .deal-card:focus-visible,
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

    .deal-card.selected {
      border-color: var(--color-secondary);
      background-color: rgba(6, 182, 212, 0.05);
    }

    .deal-info {
      display: flex;
      flex-direction: column;
      gap: 0.35rem;
      min-width: 0;
    }

    .deal-company {
      font-size: 0.75rem;
      font-weight: 600;
      color: var(--color-text-muted);
    }

    .deal-title {
      font-size: 0.875rem;
      font-weight: 600;
      color: var(--color-text-light);
    }

    .deal-summary {
      font-size: 0.8rem;
      color: var(--color-text-muted);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }

    .deal-meta-side {
      display: flex;
      flex-direction: column;
      align-items: flex-end;
      gap: 0.5rem;
    }

    .deal-value {
      font-size: 0.9rem;
      font-weight: 700;
      color: var(--color-text-light);
    }

    /* Badges */
    .badges {
      display: flex;
      gap: 0.35rem;
    }

    .badge {
      font-size: 0.6rem;
      font-weight: 700;
      text-transform: uppercase;
      padding: 2px 6px;
      border-radius: 4px;
    }

    .badge-opportunity {
      background-color: var(--color-secondary-glow);
      color: var(--color-secondary);
    }

    .badge-stage {
      background-color: rgba(255, 255, 255, 0.05);
      color: var(--color-text-muted);
      border: 1px solid var(--border-color);
    }

    .badge-category {
      background-color: rgba(99, 102, 241, 0.1);
      color: var(--color-primary);
    }

    .badge-reviewed {
      background-color: rgba(255, 255, 255, 0.02);
      color: var(--color-text-muted);
      text-decoration: line-through;
    }

    /* Detail View */
    .detail-container {
      display: flex;
      flex-direction: column;
      height: 100%;
      overflow-y: auto;
    }

    .detail-header {
      border-bottom: 1px solid var(--border-color);
      padding-bottom: 1rem;
      margin-bottom: 1rem;
    }

    .detail-body {
      flex-grow: 1;
      display: flex;
      flex-direction: column;
      gap: 1.25rem;
    }

    .field-group {
      display: flex;
      flex-direction: column;
      gap: 0.35rem;
    }

    .field-label {
      font-size: 0.7rem;
      text-transform: uppercase;
      letter-spacing: 0.5px;
      color: var(--color-text-muted);
      font-weight: 600;
    }

    .field-value {
      font-size: 0.875rem;
      color: var(--color-text-light);
      line-height: 1.5;
      background: rgba(255, 255, 255, 0.01);
      padding: 0.75rem;
      border-radius: var(--radius-sm);
      border: 1px solid rgba(255, 255, 255, 0.03);
    }

    .detail-footer {
      border-top: 1px solid var(--border-color);
      padding-top: 1rem;
      margin-top: 1rem;
      display: flex;
      justify-content: flex-end;
      gap: 0.5rem;
    }

    .btn-action {
      background-color: var(--color-primary);
      border: none;
      color: var(--color-text-light);
      padding: 0.5rem 1rem;
      font-weight: 600;
      border-radius: var(--radius-sm);
      cursor: pointer;
      font-size: 0.8rem;
      transition: var(--transition-fast);
    }

    .btn-action:hover {
      opacity: 0.9;
    }

    .btn-close {
      background: none;
      border: 1px solid var(--border-color);
      color: var(--color-text-muted);
      padding: 0.5rem 1rem;
      font-weight: 600;
      border-radius: var(--radius-sm);
      cursor: pointer;
      font-size: 0.8rem;
      transition: var(--transition-fast);
    }

    .btn-close:hover {
      color: var(--color-text);
      border-color: var(--border-color-hover);
    }

    /* States */
    .empty-state {
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      height: 250px;
      color: var(--color-text-muted);
      text-align: center;
    }

    .empty-state svg {
      width: 48px;
      height: 48px;
      stroke: var(--color-text-muted);
      fill: none;
      stroke-width: 1.5;
      margin-bottom: 0.5rem;
    }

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
      border-top-color: var(--color-secondary);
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
      .metrics-grid {
        grid-template-columns: repeat(2, 1fr);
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
    }
  `;

  connectedCallback() {
    super.connectedCallback();
    this.fetchData();
  }

  async fetchData() {
    this.loading = true;
    this.error = null;
    try {
      await Promise.all([this.fetchDeals(), this.fetchMetrics()]);
    } catch (e) {
      console.error("Failed to load CRM data:", e);
      this.error = 'Could not load CRM deals. Check your connection and try again.';
    } finally {
      this.loading = false;
    }
  }

  async fetchDeals() {
    let url = '/api/v1/crm/deals/?limit=50';
    if (this.filterOpportunity !== null) {
      url += `&is_opportunity=${this.filterOpportunity}`;
    }
    const response = await fetch(url);
    if (!response.ok) throw new Error(`Deals request failed (${response.status})`);
    this.deals = await response.json();
  }

  async fetchMetrics() {
    const response = await fetch('/api/v1/crm/metrics/summary');
    if (response.ok) {
      this.metrics = await response.json();
    }
  }

  async selectDeal(id: string) {
    this.selectedId = id;
    this.detailLoading = true;
    try {
      const response = await fetch(`/api/v1/crm/deals/${id}`);
      if (response.ok) {
        this.selectedDeal = await response.json();
      }
    } catch (e) {
      console.error("Failed to fetch deal detail:", e);
    } finally {
      this.detailLoading = false;
    }
  }

  async toggleReviewed(deal: CRMDealDetail) {
    try {
      const response = await fetch(`/api/v1/crm/deals/${deal.id}`, {
        method: 'PATCH',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ reviewed: !deal.reviewed })
      });
      if (response.ok) {
        const updated = await response.json();
        this.selectedDeal = { ...deal, reviewed: updated.reviewed };
        // Refresh list & metrics
        await this.fetchDeals();
        await this.fetchMetrics();
      }
    } catch (e) {
      console.error("Failed to update reviewed status:", e);
    }
  }

  async triggerIngest() {
    this.loading = true;
    try {
      const response = await fetch('/api/v1/crm/ingest', { method: 'POST' });
      if (response.ok) {
        await this.fetchData();
      }
    } catch (e) {
      console.error("Failed to trigger CRM ingestion:", e);
    } finally {
      this.loading = false;
    }
  }

  setFilter(val: boolean | null) {
    this.filterOpportunity = val;
    this.fetchDeals();
  }

  formatCurrency(value: number): string {
    return new Intl.NumberFormat('de-DE', { style: 'currency', currency: 'EUR' }).format(value);
  }

  render() {
    return html`
      <header>
        <div>
          <h1>CRM Pipeline Curated Pool</h1>
          <div class="subtitle">Platform Generalization Data Partition: pool.crm_deals</div>
        </div>
        <button class="btn-sync" title="Fetch CRM deals and run them through the AI opportunity evaluation" @click=${this.triggerIngest}>Ingest HubSpot deals</button>
      </header>

      <!-- Metrics -->
      <div class="metrics-grid">
        <div class="metric-card">
          <div class="metric-title">Total Deals Ingested</div>
          <div class="metric-value">${this.metrics?.total_deals || 0}</div>
        </div>
        <div class="metric-card">
          <div class="metric-title">Total Pipeline Value</div>
          <div class="metric-value">${this.formatCurrency(this.metrics?.total_value || 0)}</div>
        </div>
        <div class="metric-card">
          <div class="metric-title">Opportunities Detected</div>
          <div class="metric-value" style="color: var(--color-secondary);">${this.metrics?.total_opportunities || 0}</div>
        </div>
        <div class="metric-card">
          <div class="metric-title">Opp. Est. Value</div>
          <div class="metric-value" style="color: var(--color-secondary);">${this.formatCurrency(this.metrics?.opportunity_value || 0)}</div>
        </div>
      </div>

      <!-- Main Section -->
      <div class="main-layout">
        <div class="left-col">
          <div class="filter-bar">
            <button class="filter-btn ${this.filterOpportunity === null ? 'active' : ''}" title="Show every imported CRM deal" @click=${() => this.setFilter(null)}>All Deals</button>
            <button class="filter-btn ${this.filterOpportunity === true ? 'active' : ''}" title="Show only deals the AI flagged as business opportunities" @click=${() => this.setFilter(true)}>Opportunities Only</button>
          </div>

          ${this.error
            ? html`<div class="error-banner" role="alert">
                <span>${this.error}</span>
                <button class="btn-retry" title="Try loading the deals again" @click=${() => this.fetchData()}>Retry</button>
              </div>`
            : ''}

          ${this.loading
            ? html`<div class="loader" role="status" aria-live="polite"><div class="spinner"></div>Loading CRM data…</div>`
            : this.error
              ? ''
              : this.deals.length === 0
              ? html`
                  <div class="empty-state">
                    <svg viewBox="0 0 24 24">
                      <polygon points="12,2 2,22 22,22"></polygon>
                    </svg>
                    <h3>No CRM Deals found</h3>
                    <p class="subtitle">Click "Ingest HubSpot deals" to seed and process mock records.</p>
                  </div>
                `
              : html`
                  <div class="list-container">
                    ${this.deals.map(deal => html`
                      <button
                        type="button"
                        class="deal-card ${this.selectedId === deal.id ? 'selected' : ''}"
                        aria-pressed=${this.selectedId === deal.id ? 'true' : 'false'}
                        aria-label=${`Deal: ${deal.title} at ${deal.company}. Urgency ${deal.urgency || 1} of 5.`}
                        @click=${() => this.selectDeal(deal.id)}
                      >
                        <div class="deal-info">
                          <div class="deal-company">${deal.company} • ${deal.contact_name || 'No Contact'}</div>
                          <div class="deal-title">${deal.title}</div>
                          <div class="deal-summary">${deal.summary || 'Awaiting analysis...'}</div>
                          <div class="badges">
                            ${deal.is_business_opportunity ? html`<span class="badge badge-opportunity">Opportunity</span>` : ''}
                            ${deal.deal_stage ? html`<span class="badge badge-stage">${deal.deal_stage}</span>` : ''}
                            ${deal.category ? html`<span class="badge badge-category">${deal.category}</span>` : ''}
                            ${deal.reviewed ? html`<span class="badge badge-reviewed">Reviewed</span>` : ''}
                          </div>
                        </div>
                        <div class="deal-meta-side">
                          <div class="deal-value">${this.formatCurrency(deal.deal_value || 0)}</div>
                          <div style="font-size: 0.7rem; color: var(--color-text-muted)">Urgency: ${deal.urgency || 1}/5</div>
                        </div>
                      </button>
                    `)}
                  </div>
                `}
        </div>

        <div class="right-col">
          ${this.detailLoading
            ? html`<div class="loader"><div class="spinner"></div>Loading deal evaluation details...</div>`
            : this.selectedDeal
              ? html`
                  <div class="detail-container">
                    <div class="detail-header">
                      <h2 style="margin: 0; color: var(--color-text-light); font-size: 1.25rem;">${this.selectedDeal.title}</h2>
                      <div class="subtitle">${this.selectedDeal.company} • Value: ${this.formatCurrency(this.selectedDeal.deal_value || 0)}</div>
                    </div>
                    <div class="detail-body">
                      <div class="field-group">
                        <div class="field-label">Cleaned Customer Notes (PII Restored)</div>
                        <div class="field-value" style="white-space: pre-wrap;">${this.selectedDeal.notes}</div>
                      </div>
                      <div class="field-group">
                        <div class="field-label">AI Summary</div>
                        <div class="field-value">${this.selectedDeal.summary || 'None'}</div>
                      </div>
                      <div class="field-group">
                        <div class="field-label">Customer Intent</div>
                        <div class="field-value">${this.selectedDeal.sender_intent || 'None'}</div>
                      </div>
                      <div class="field-group">
                        <div class="field-label">Suggested Business Actions</div>
                        <div class="field-value">${this.selectedDeal.suggested_action || 'None'}</div>
                      </div>
                      <div class="field-group" style="display: grid; grid-template-columns: 1fr 1fr; gap: 1rem;">
                        <div>
                          <div class="field-label">Category Match</div>
                          <div class="field-value">${this.selectedDeal.category || 'General'}</div>
                        </div>
                        <div>
                          <div class="field-label">AI Confidence</div>
                          <div class="field-value">${Math.round((this.selectedDeal.confidence || 0.5) * 100)}%</div>
                        </div>
                      </div>
                    </div>
                    <div class="detail-footer">
                      <button class="btn-close" title="Close the deal detail panel" @click=${() => { this.selectedDeal = null; this.selectedId = null; }}>Close</button>
                      <button class="btn-action" title="Toggle whether this deal counts as handled — reviewed deals leave the active opportunity list" style="background-color: ${this.selectedDeal.reviewed ? 'var(--color-text-muted)' : 'var(--color-secondary)'}" @click=${() => this.toggleReviewed(this.selectedDeal!)}>
                        ${this.selectedDeal.reviewed ? 'Mark Unreviewed' : 'Mark Reviewed'}
                      </button>
                    </div>
                  </div>
                `
              : html`
                  <div class="empty-state" style="height: 100%">
                    <svg viewBox="0 0 24 24">
                      <circle cx="12" cy="12" r="10"></circle>
                      <line x1="12" y1="16" x2="12" y2="12"></line>
                      <line x1="12" y1="8" x2="12.01" y2="8"></line>
                    </svg>
                    <h3>No Deal Selected</h3>
                    <p class="subtitle">Click on any deal card in the list to view its sovereign AI analysis, intent triage, and re-hydrated logs.</p>
                  </div>
                `}
        </div>
      </div>
    `;
  }
}
