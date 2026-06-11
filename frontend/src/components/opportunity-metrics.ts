import { LitElement, html, css } from 'lit';
import { customElement, state } from 'lit/decorators.js';

import './chart-line';
import './chart-bar';

interface SummaryStats {
  total_emails: number;
  total_opportunities: number;
  unreviewed_opportunities: number;
  reviewed_opportunities: number;
  average_urgency: number;
}

interface CategoryDist {
  category: string;
  count: number;
}

interface TrendPoint {
  time_bucket: string;
  count: number;
}

@customElement('opportunity-metrics')
export class OpportunityMetrics extends LitElement {
  @state() private summary: SummaryStats | null = null;
  @state() private categories: CategoryDist[] = [];
  @state() private trend: TrendPoint[] = [];
  @state() private trendPeriod: 'day' | 'week' | 'month' = 'day';

  static styles = css`
    :host {
      display: flex;
      flex-direction: column;
      gap: 1.5rem;
      width: 100%;
      margin-bottom: 2rem;
    }

    /* KPI Summary Cards Grid */
    .kpi-container {
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
      gap: 1.25rem;
    }

    .kpi-card {
      background-color: var(--bg-surface);
      border: 1px solid var(--border-color);
      border-radius: var(--radius-lg);
      padding: 1.25rem;
      display: flex;
      flex-direction: column;
      gap: 0.35rem;
      position: relative;
      min-width: 0;
    }

    .kpi-card::after {
      content: '';
      position: absolute;
      bottom: 0;
      left: 10%;
      width: 80%;
      height: 1px;
      background: linear-gradient(90deg, transparent, var(--border-color-hover), transparent);
    }

    .kpi-label {
      font-size: 0.75rem;
      font-weight: 600;
      text-transform: uppercase;
      letter-spacing: 0.5px;
      color: var(--color-text-muted);
    }

    .kpi-value {
      font-size: 1.85rem;
      font-weight: 700;
      color: var(--color-text-light);
      display: flex;
      align-items: baseline;
      gap: 0.5rem;
    }

    .kpi-subtext {
      font-size: 0.75rem;
      color: var(--color-text-muted);
    }

    .kpi-card.highlight {
      background: linear-gradient(135deg, rgba(99, 102, 241, 0.02) 0%, rgba(6, 182, 212, 0.02) 100%);
      border-color: rgba(99, 102, 241, 0.2);
    }

    .kpi-card.highlight .kpi-value {
      color: var(--color-secondary);
      text-shadow: 0 0 10px rgba(6, 182, 212, 0.15);
    }

    /* Analytics Chart Grid */
    .charts-container {
      display: grid;
      grid-template-columns: 3fr 2fr;
      gap: 1.5rem;
    }

    .chart-panel {
      background-color: var(--bg-surface);
      border: 1px solid var(--border-color);
      border-radius: var(--radius-lg);
      padding: 1.25rem;
      display: flex;
      flex-direction: column;
      gap: 1rem;
      min-height: 240px;
      min-width: 0;
    }

    .chart-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
    }

    .chart-title {
      font-size: 0.85rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.5px;
      color: var(--color-text-muted);
    }

    /* Trend Period Filter Controls */
    .period-controls {
      display: flex;
      gap: 0.35rem;
      background-color: var(--bg-app);
      padding: 2px;
      border-radius: var(--radius-sm);
      border: 1px solid var(--border-color);
    }

    .period-btn {
      background: none;
      border: none;
      color: var(--color-text-muted);
      padding: 0.5rem 0.75rem;
      border-radius: 4px;
      font-size: 0.65rem;
      font-weight: 600;
      cursor: pointer;
      text-transform: uppercase;
      transition: var(--transition-fast);
    }

    .period-btn.active {
      background-color: var(--bg-surface-hover);
      color: var(--color-text-light);
    }

    .chart-content {
      flex-grow: 1;
      display: flex;
      align-items: center;
      justify-content: center;
    }

    @media (max-width: 768px) {
      .charts-container {
        grid-template-columns: 1fr;
      }
      .chart-header {
        flex-wrap: wrap;
        gap: 0.5rem;
      }
    }
  `;

  connectedCallback() {
    super.connectedCallback();
    this.refreshMetrics();
    // Re-fetch metrics whenever list changes
    window.addEventListener('inbox-refresh', () => this.refreshMetrics());
  }

  async refreshMetrics() {
    try {
      await Promise.all([
        this.fetchSummary(),
        this.fetchCategories(),
        this.fetchTrend()
      ]);
    } catch (e) {
      console.error("Failed to load metrics dashboard data:", e);
    }
  }

  private async fetchSummary() {
    const res = await fetch('/api/v1/metrics/summary');
    if (res.ok) this.summary = await res.json();
  }

  private async fetchCategories() {
    const res = await fetch('/api/v1/metrics/categories');
    if (res.ok) this.categories = await res.json();
  }

  private async fetchTrend() {
    const res = await fetch(`/api/v1/metrics/opportunities-trend?period=${this.trendPeriod}`);
    if (res.ok) this.trend = await res.json();
  }

  private setTrendPeriod(period: 'day' | 'week' | 'month') {
    this.trendPeriod = period;
    this.fetchTrend();
  }

  render() {
    if (!this.summary) return '';

    return html`
      <!-- KPIs Block -->
      <div class="kpi-container">
        <div class="kpi-card highlight">
          <span class="kpi-label">Active Opportunities</span>
          <span class="kpi-value">
            ${this.summary.unreviewed_opportunities}
            <span class="kpi-subtext" style="font-size: 0.85rem; font-weight: 500;">
              / ${this.summary.total_opportunities} total
            </span>
          </span>
          <span class="kpi-subtext">Unresolved leads needing response</span>
        </div>

        <div class="kpi-card">
          <span class="kpi-label">Avg Opportunity Urgency</span>
          <span class="kpi-value">
            ${this.summary.average_urgency}
            <span class="kpi-subtext" style="font-size: 0.85rem;">/ 5.0</span>
          </span>
          <span class="kpi-subtext">Weighted critical business leads rating</span>
        </div>

        <div class="kpi-card">
          <span class="kpi-label">Classified Volume</span>
          <span class="kpi-value">${this.summary.total_emails}</span>
          <span class="kpi-subtext">Total scan metrics parsed in the lake</span>
        </div>
      </div>

      <!-- Charts Block -->
      <div class="charts-container">
        <!-- Trend chart panel -->
        <div class="chart-panel">
          <div class="chart-header">
            <span class="chart-title">Opportunity Ingestion Trend</span>
            <div class="period-controls">
              <button
                class="period-btn ${this.trendPeriod === 'day' ? 'active' : ''}"
                title="Group the ingestion trend by day"
                @click=${() => this.setTrendPeriod('day')}
              >
                Day
              </button>
              <button
                class="period-btn ${this.trendPeriod === 'week' ? 'active' : ''}"
                title="Group the ingestion trend by week"
                @click=${() => this.setTrendPeriod('week')}
              >
                Week
              </button>
              <button
                class="period-btn ${this.trendPeriod === 'month' ? 'active' : ''}"
                title="Group the ingestion trend by month"
                @click=${() => this.setTrendPeriod('month')}
              >
                Month
              </button>
            </div>
          </div>
          <div class="chart-content">
            <chart-line .data=${this.trend}></chart-line>
          </div>
        </div>

        <!-- Category distribution panel -->
        <div class="chart-panel">
          <div class="chart-header">
            <span class="chart-title">Category Distribution</span>
          </div>
          <div class="chart-content" style="align-items: flex-start; justify-content: flex-start; padding-top:0.5rem;">
            <chart-bar .data=${this.categories}></chart-bar>
          </div>
        </div>
      </div>
    `;
  }
}
