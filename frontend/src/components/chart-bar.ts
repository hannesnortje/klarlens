import { LitElement, html, css } from 'lit';
import { customElement, property } from 'lit/decorators.js';

interface BarData {
  category: string;
  count: number;
}

@customElement('chart-bar')
export class ChartBar extends LitElement {
  @property({ type: Array }) data: BarData[] = [];

  static styles = css`
    :host {
      display: block;
      width: 100%;
      height: 100%;
    }

    .chart-container {
      display: flex;
      flex-direction: column;
      gap: 0.85rem;
      width: 100%;
    }

    .bar-row {
      display: grid;
      grid-template-columns: minmax(80px, 120px) 1fr auto;
      align-items: center;
      gap: 0.75rem;
      font-size: 0.8rem;
    }

    .category-label {
      color: var(--color-text-muted);
      font-weight: 500;
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
    }

    .bar-track {
      height: 8px;
      background-color: var(--border-color);
      border-radius: 4px;
      overflow: hidden;
      width: 100%;
    }

    .bar-fill {
      height: 100%;
      background: linear-gradient(90deg, var(--color-primary) 0%, var(--color-secondary) 100%);
      border-radius: 4px;
      transition: width 0.6s cubic-bezier(0.4, 0, 0.2, 1);
      width: 0%;
    }

    .bar-count {
      color: var(--color-text-light);
      font-weight: 700;
      text-align: right;
    }

    .empty-text {
      color: var(--color-text-muted);
      text-align: center;
      font-size: 0.8rem;
      padding: 2rem;
    }
  `;

  render() {
    if (!this.data || this.data.length === 0) {
      return html`<div class="empty-text">No category distribution data available</div>`;
    }

    // Find max count to scale widths
    const maxCount = Math.max(...this.data.map(d => d.count), 1);

    return html`
      <div class="chart-container">
        ${this.data.map(d => {
          const widthPercentage = (d.count / maxCount) * 100;
          return html`
            <div class="bar-row">
              <span class="category-label" title=${d.category}>${d.category}</span>
              <div class="bar-track">
                <div class="bar-fill" style="width: ${widthPercentage}%"></div>
              </div>
              <span class="bar-count">${d.count}</span>
            </div>
          `;
        })}
      </div>
    `;
  }
}
