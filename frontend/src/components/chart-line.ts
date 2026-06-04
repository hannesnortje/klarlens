import { LitElement, html, css } from 'lit';
import { customElement, property } from 'lit/decorators.js';

interface TrendData {
  time_bucket: string;
  count: number;
}

@customElement('chart-line')
export class ChartLine extends LitElement {
  @property({ type: Array }) data: TrendData[] = [];

  static styles = css`
    :host {
      display: block;
      width: 100%;
      height: 100%;
    }

    svg {
      width: 100%;
      height: 100%;
      overflow: visible;
    }

    .grid-line {
      stroke: var(--border-color);
      stroke-width: 1;
      stroke-dasharray: 4, 4;
    }

    .axis-line {
      stroke: var(--border-color);
      stroke-width: 1.5;
    }

    .chart-line {
      stroke: url(#lineGradient);
      stroke-width: 2.5;
      fill: none;
      stroke-linecap: round;
      stroke-linejoin: round;
    }

    .chart-area {
      fill: url(#areaGradient);
      opacity: 0.15;
    }

    .chart-dot {
      fill: var(--bg-surface);
      stroke: var(--color-secondary);
      stroke-width: 2;
      transition: r 0.15s ease;
      cursor: pointer;
    }

    .chart-dot:hover {
      r: 6;
      stroke: var(--color-text-light);
    }

    .axis-text {
      fill: var(--color-text-muted);
      font-size: 0.65rem;
      font-family: inherit;
      text-anchor: middle;
    }

    .empty-text {
      color: var(--color-text-muted);
      text-align: center;
      font-size: 0.8rem;
      padding: 2rem;
    }
  `;

  render() {
    if (!this.data || this.data.length < 2) {
      return html`<div class="empty-text">Awaiting more pipeline data points...</div>`;
    }

    // Chart Dimensions
    const width = 500;
    const height = 150;
    const padding = { top: 20, right: 20, bottom: 25, left: 30 };

    const chartWidth = width - padding.left - padding.right;
    const chartHeight = height - padding.top - padding.bottom;

    // Scale calculations
    const maxCount = Math.max(...this.data.map(d => d.count), 4); // Min ceiling of 4 for spacing
    const yRatio = chartHeight / maxCount;
    const xRatio = chartWidth / (this.data.length - 1);

    // Build SVG path points
    const points = this.data.map((d, i) => {
      const x = padding.left + i * xRatio;
      const y = height - padding.bottom - d.count * yRatio;
      return { x, y, val: d.count, label: d.time_bucket };
    });

    const linePath = points.map((p, i) => `${i === 0 ? 'M' : 'L'} ${p.x} ${p.y}`).join(' ');
    
    // Close area polygon path
    const areaPath = `
      ${linePath} 
      L ${points[points.length - 1].x} ${height - padding.bottom} 
      L ${points[0].x} ${height - padding.bottom} Z
    `;

    // format bucket label (e.g. 2026-06-04 -> 04.06)
    const formatBucket = (str: string) => {
      const match = str.match(/-(\d{2})-(\d{2})$/);
      return match ? `${match[2]}.${match[1]}` : str.replace(/^\d{4}-/, '');
    };

    return html`
      <svg viewBox="0 0 ${width} ${height}">
        <defs>
          <linearGradient id="lineGradient" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stop-color="var(--color-primary)" />
            <stop offset="100%" stop-color="var(--color-secondary)" />
          </linearGradient>
          <linearGradient id="areaGradient" x1="0" y1="0" x2="0" y2="1">
            <stop offset="0%" stop-color="var(--color-primary)" stop-opacity="0.8" />
            <stop offset="100%" stop-color="var(--color-primary)" stop-opacity="0" />
          </linearGradient>
        </defs>

        <!-- Grid Lines -->
        ${Array.from({ length: 5 }).map((_, idx) => {
          const yVal = padding.top + idx * (chartHeight / 4);
          return html`
            <line x1=${padding.left} y1=${yVal} x2=${width - padding.right} y2=${yVal} class="grid-line" />
          `;
        })}

        <!-- Bottom Axis Line -->
        <line 
          x1=${padding.left} 
          y1=${height - padding.bottom} 
          x2=${width - padding.right} 
          y2=${height - padding.bottom} 
          class="axis-line" 
        />

        <!-- Area Fill -->
        <path d=${areaPath} class="chart-area" />

        <!-- Line Path -->
        <path d=${linePath} class="chart-line" />

        <!-- Highlight Dots -->
        ${points.map(p => html`
          <circle 
            cx=${p.x} 
            cy=${p.y} 
            r="4" 
            class="chart-dot" 
            title="Date: ${p.label}, Count: ${p.val}"
          />
        `)}

        <!-- X Axis Labels -->
        ${points.map((p, i) => {
          // Render alternate labels if data length is large to avoid cluttering
          if (points.length > 10 && i % 2 !== 0) return '';
          return html`
            <text x=${p.x} y=${height - padding.bottom + 15} class="axis-text">${formatBucket(p.label)}</text>
          `;
        })}

        <!-- Y Axis Labels -->
        <text x=${padding.left - 8} y=${padding.top + 4} class="axis-text" style="text-anchor: end;">
          ${maxCount}
        </text>
        <text x=${padding.left - 8} y=${height - padding.bottom + 4} class="axis-text" style="text-anchor: end;">
          0
        </text>
      </svg>
    `;
  }
}
