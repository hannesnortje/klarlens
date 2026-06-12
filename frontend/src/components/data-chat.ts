import { LitElement, html, css } from 'lit';
import { customElement, state } from 'lit/decorators.js';
import { authorizeWsUrl } from '../auth';
import './chart-bar';
import './chart-line';

interface MessageCitation {
  id: string;
  subject: string;
  sender: string;
}

interface ChatMessage {
  sender: 'user' | 'assistant';
  text: string;
  type?: 'text' | 'analytics';
  visualization?: 'chart_bar' | 'chart_line' | 'table' | 'metric_value';
  sql?: string;
  chartData?: any[];
  chartConfig?: any;
  citations?: MessageCitation[];
}

@customElement('data-chat')
export class DataChat extends LitElement {
  @state() private messages: ChatMessage[] = [
    { sender: 'assistant', text: 'Hello! I am your klarlens BI assistant. Ask me anything about your triaged email backlog and opportunities.' }
  ];
  @state() private inputValue = '';
  @state() private isGenerating = false;
  @state() private currentStreamedText = '';
  @state() private currentCitations: MessageCitation[] = [];
  @state() private currentAnalytics: {
    sql?: string;
    visualization?: 'chart_bar' | 'chart_line' | 'table' | 'metric_value';
    config?: any;
    data?: any[];
  } | null = null;

  private ws: WebSocket | null = null;

  static styles = css`
    :host {
      display: flex;
      flex-direction: column;
      height: 100%;
      background-color: var(--bg-sidebar);
      border-left: 1px solid var(--border-color);
      box-shadow: var(--shadow-sm);
      overflow: hidden;
    }

    header {
      padding: 1.25rem 1.5rem;
      border-bottom: 1px solid var(--border-color);
      display: flex;
      align-items: center;
      gap: 0.5rem;
      background-color: var(--bg-surface);
    }

    header svg {
      width: 20px;
      height: 20px;
      stroke: var(--color-secondary);
      fill: none;
      stroke-width: 2;
    }

    header h3 {
      font-size: 0.9rem;
      font-weight: 700;
      color: var(--color-text-light);
      text-transform: uppercase;
      letter-spacing: 0.5px;
    }

    /* Message List */
    .message-container {
      flex-grow: 1;
      overflow-y: auto;
      padding: 1.5rem;
      display: flex;
      flex-direction: column;
      gap: 1.25rem;
    }

    .msg-bubble {
      max-width: 85%;
      padding: 0.85rem 1rem;
      border-radius: var(--radius-md);
      font-size: 0.85rem;
      line-height: 1.5;
      display: flex;
      flex-direction: column;
      gap: 0.5rem;
    }

    .msg-bubble.user {
      align-self: flex-end;
      background-color: var(--color-primary);
      color: var(--color-text-light);
      border-bottom-right-radius: 2px;
      box-shadow: 0 4px 10px rgba(99, 102, 241, 0.2);
    }

    .msg-bubble.assistant {
      align-self: flex-start;
      background-color: var(--bg-surface);
      border: 1px solid var(--border-color);
      color: var(--color-text);
      border-bottom-left-radius: 2px;
    }

    /* Citations Block */
    .citations-box {
      display: flex;
      flex-wrap: wrap;
      gap: 0.35rem;
      margin-top: 0.25rem;
      border-top: 1px dashed var(--border-color);
      padding-top: 0.5rem;
    }

    .citation-tag {
      background-color: var(--color-secondary-glow);
      border: 1px solid rgba(6, 182, 212, 0.3);
      color: var(--color-secondary);
      font-size: 0.65rem;
      font-weight: 600;
      padding: 2px 6px;
      border-radius: 4px;
      cursor: pointer;
      transition: var(--transition-fast);
      display: flex;
      align-items: center;
      gap: 0.25rem;
    }

    .citation-tag:hover {
      background-color: var(--color-secondary);
      color: var(--bg-app);
    }

    /* Typing/Thinking Loader Indicator */
    .typing-indicator {
      display: flex;
      gap: 4px;
      align-items: center;
      justify-content: flex-start;
      padding: 0.5rem;
    }

    .dot {
      width: 6px;
      height: 6px;
      background-color: var(--color-text-muted);
      border-radius: 50%;
      animation: wave 1.2s infinite ease-in-out;
    }

    .dot:nth-child(2) { animation-delay: 0.2s; }
    .dot:nth-child(3) { animation-delay: 0.4s; }

    @keyframes wave {
      0%, 60%, 100% { transform: translateY(0); }
      30% { transform: translateY(-4px); }
    }

    /* Chat Input Form */
    form {
      padding: 1rem 1.5rem;
      border-top: 1px solid var(--border-color);
      background-color: var(--bg-surface);
      display: grid;
      grid-template-columns: 1fr auto;
      gap: 0.75rem;
      align-items: center;
    }

    input {
      background-color: var(--bg-app);
      border: 1px solid var(--border-color);
      color: var(--color-text-light);
      padding: 0.75rem;
      border-radius: var(--radius-sm);
      font-family: inherit;
      font-size: 0.85rem;
      min-width: 0;
    }

    input:focus {
      outline: none;
      border-color: var(--color-primary);
    }

    .btn-send {
      background-color: var(--color-primary);
      border: none;
      color: var(--color-text-light);
      padding: 0.75rem 1.25rem;
      font-weight: 600;
      border-radius: var(--radius-sm);
      cursor: pointer;
      font-size: 0.85rem;
      transition: var(--transition-fast);
      display: flex;
      align-items: center;
      justify-content: center;
    }

    .btn-send:hover {
      opacity: 0.9;
    }

    .btn-send:disabled {
      background-color: var(--border-color);
      color: var(--color-text-muted);
      cursor: not-allowed;
    }

    /* SQL details styling */
    .sql-details {
      margin-top: 0.5rem;
      font-size: 0.75rem;
      border: 1px solid var(--border-color);
      border-radius: var(--radius-sm);
      background-color: var(--bg-sidebar);
      padding: 0.35rem 0.5rem;
      width: 100%;
      box-sizing: border-box;
    }
    
    .sql-details summary {
      cursor: pointer;
      color: var(--color-secondary);
      font-weight: 600;
      user-select: none;
    }
    
    .sql-details pre {
      margin-top: 0.5rem;
      padding: 0.5rem;
      background-color: rgba(0, 0, 0, 0.2);
      border-radius: var(--radius-sm);
      overflow-x: auto;
      white-space: pre-wrap;
      word-break: break-all;
      color: #a7f3d0;
      font-family: monospace;
    }

    /* Analytics Widget wrapper */
    .analytics-widget {
      margin-top: 0.75rem;
      padding: 1.25rem;
      background: linear-gradient(135deg, var(--bg-sidebar) 0%, var(--bg-surface) 100%);
      border: 1px solid var(--border-color);
      border-radius: var(--radius-md);
      box-shadow: var(--shadow-sm);
      backdrop-filter: blur(10px);
      transition: all 0.3s ease;
      overflow: hidden;
      width: 100%;
      box-sizing: border-box;
    }
    
    .analytics-widget:hover {
      border-color: var(--color-primary);
      box-shadow: 0 8px 30px rgba(99, 102, 241, 0.1);
    }
    
    .analytics-widget h4 {
      margin: 0 0 1rem 0;
      font-size: 0.85rem;
      font-weight: 600;
      color: var(--color-text-light);
      letter-spacing: 0.5px;
    }

    /* Chart Widget Height */
    .chart-widget {
      height: 250px;
      display: flex;
      flex-direction: column;
    }
    
    .chart-widget chart-bar,
    .chart-widget chart-line {
      flex: 1;
      min-height: 0;
      width: 100%;
    }

    /* Metric KPI Card */
    .metric-widget {
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      text-align: center;
      padding: 1.5rem 1rem;
    }
    
    .metric-label {
      font-size: 0.75rem;
      font-weight: 600;
      color: var(--color-text-muted);
      text-transform: uppercase;
      letter-spacing: 1px;
      margin-bottom: 0.25rem;
    }
    
    .metric-val {
      font-size: 2.25rem;
      font-weight: 800;
      background: linear-gradient(90deg, var(--color-primary) 0%, var(--color-secondary) 100%);
      -webkit-background-clip: text;
      -webkit-text-fill-color: transparent;
      margin: 0.25rem 0;
      letter-spacing: -1px;
    }
    
    .metric-title {
      font-size: 0.75rem;
      color: var(--color-text-muted);
      margin-top: 0.25rem;
    }

    /* Table Widget Styling */
    .table-widget {
      max-height: 300px;
      display: flex;
      flex-direction: column;
    }
    
    .table-scroll {
      overflow: auto;
      flex: 1;
      width: 100%;
      border-radius: var(--radius-sm);
      border: 1px solid var(--border-color);
    }
    
    table {
      width: 100%;
      border-collapse: collapse;
      font-size: 0.8rem;
      text-align: left;
    }
    
    th {
      background-color: var(--bg-sidebar);
      color: var(--color-text-light);
      padding: 0.75rem 1rem;
      font-weight: 600;
      border-bottom: 1px solid var(--border-color);
      position: sticky;
      top: 0;
      z-index: 1;
    }
    
    td {
      padding: 0.75rem 1rem;
      border-bottom: 1px solid var(--border-color);
      color: var(--color-text);
      white-space: nowrap;
      overflow: hidden;
      text-overflow: ellipsis;
      max-width: 200px;
    }
    
    tr:last-child td {
      border-bottom: none;
    }
    
    tr:hover td {
      background-color: rgba(99, 102, 241, 0.05);
      color: var(--color-text-light);
    }

    @media (max-width: 768px) {
      .msg-bubble {
        max-width: 95%;
      }
    }
  `;

  connectedCallback() {
    super.connectedCallback();
    this.connectChatWebSocket();
  }

  disconnectedCallback() {
    super.disconnectedCallback();
    if (this.ws) this.ws.close();
  }

  private connectChatWebSocket() {
    const loc = window.location;
    const proto = loc.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = authorizeWsUrl(`${proto}//${loc.host}/ws/chat`);

    this.ws = new WebSocket(wsUrl);

    this.ws.onmessage = (event) => {
      try {
        const payload = JSON.parse(event.data);
        
        if (payload.event === 'token') {
          this.currentStreamedText += payload.text;
          this.requestUpdate();
          this.scrollToBottom();
        } else if (payload.event === 'analytics') {
          this.currentAnalytics = {
            sql: payload.sql,
            visualization: payload.visualization,
            config: payload.config,
            data: payload.data
          };
        } else if (payload.event === 'done') {
          this.isGenerating = false;
          this.currentCitations = payload.citations || [];
          
          // Commit streamed message to list (prefer the server's final
          // rehydrated full_text over the accumulated stream when present)
          this.messages = [
            ...this.messages,
            {
              sender: 'assistant',
              text: payload.full_text || this.currentStreamedText,
              type: this.currentAnalytics ? 'analytics' : 'text',
              sql: this.currentAnalytics?.sql,
              visualization: this.currentAnalytics?.visualization,
              chartConfig: this.currentAnalytics?.config,
              chartData: this.currentAnalytics?.data,
              citations: this.currentCitations
            }
          ];
          
          // Reset temp states
          this.currentStreamedText = '';
          this.currentCitations = [];
          this.currentAnalytics = null;
          this.requestUpdate();
          this.scrollToBottom();
        }
      } catch (e) {
        console.error("Error reading WS chat payload:", e);
      }
    };

    this.ws.onclose = () => {
      setTimeout(() => this.connectChatWebSocket(), 5000);
    };
  }

  private handleSend(e: Event) {
    e.preventDefault();
    if (!this.inputValue.trim() || this.isGenerating) return;

    const userText = this.inputValue;
    this.messages = [...this.messages, { sender: 'user', text: userText }];
    this.inputValue = '';
    
    this.isGenerating = true;
    this.currentStreamedText = '';
    this.currentCitations = [];

    // Send query to WS
    if (this.ws && this.ws.readyState === WebSocket.OPEN) {
      this.ws.send(JSON.stringify({ message: userText }));
    } else {
      // Re-connect and alert
      this.isGenerating = false;
      this.messages = [
        ...this.messages,
        { sender: 'assistant', text: 'Chat connection lost. Please wait a moment while I reconnect...' }
      ];
    }
    
    this.scrollToBottom();
  }

  private scrollToBottom() {
    setTimeout(() => {
      const container = this.shadowRoot?.querySelector('.message-container');
      if (container) {
        container.scrollTop = container.scrollHeight;
      }
    }, 50);
  }

  private openCitation(emailId: string) {
    this.dispatchEvent(new CustomEvent('email-selected', {
      detail: { id: emailId },
      bubbles: true,
      composed: true
    }));
  }

  private formatSenderName(sender: string): string {
    const match = sender.match(/^([^<]+)/);
    return match ? match[1].trim().replace(/"/g, '') : sender;
  }

  private renderAnalyticsWidget(msg: ChatMessage) {
    if (!msg.visualization || !msg.chartData) return '';

    const sqlDetails = msg.sql 
      ? html`
          <details class="sql-details">
            <summary>View SQL Query</summary>
            <pre><code>${msg.sql}</code></pre>
          </details>
        `
      : '';

    let widgetContent = html``;

    if (msg.visualization === 'chart_bar') {
      const xKey = msg.chartConfig?.xKey || 'category';
      const yKey = msg.chartConfig?.yKey || 'count';
      const mappedData = msg.chartData.map((row: any) => ({
        category: String(row[xKey] ?? ''),
        count: Number(row[yKey] ?? 0)
      }));
      widgetContent = html`
        <div class="analytics-widget chart-widget">
          <h4>${msg.chartConfig?.title || 'Distribution Chart'}</h4>
          <chart-bar .data=${mappedData}></chart-bar>
        </div>
      `;
    } else if (msg.visualization === 'chart_line') {
      const xKey = msg.chartConfig?.xKey || 'day';
      const yKey = msg.chartConfig?.yKey || 'count';
      const mappedData = msg.chartData.map((row: any) => ({
        time_bucket: String(row[xKey] ?? ''),
        count: Number(row[yKey] ?? 0)
      }));
      widgetContent = html`
        <div class="analytics-widget chart-widget">
          <h4>${msg.chartConfig?.title || 'Trend Chart'}</h4>
          <chart-line .data=${mappedData}></chart-line>
        </div>
      `;
    } else if (msg.visualization === 'metric_value') {
      const valKey = msg.chartConfig?.valueKey || (msg.chartData[0] ? Object.keys(msg.chartData[0])[0] : 'value');
      let metricVal = msg.chartData[0] ? msg.chartData[0][valKey] : '0';
      if (typeof metricVal === 'number' && !Number.isInteger(metricVal)) {
        metricVal = metricVal.toFixed(2);
      }
      widgetContent = html`
        <div class="analytics-widget metric-widget">
          <div class="metric-label">${msg.chartConfig?.label || valKey.replace(/_/g, ' ')}</div>
          <div class="metric-val">${metricVal}</div>
          <div class="metric-title">${msg.chartConfig?.title || ''}</div>
        </div>
      `;
    } else if (msg.visualization === 'table') {
      const columns = msg.chartConfig?.columns || (msg.chartData[0] ? Object.keys(msg.chartData[0]) : []);
      widgetContent = html`
        <div class="analytics-widget table-widget">
          <h4>${msg.chartConfig?.title || 'Query Results'}</h4>
          <div class="table-scroll">
            <table>
              <thead>
                <tr>
                  ${columns.map((col: string) => html`<th>${col.replace(/_/g, ' ').toUpperCase()}</th>`)}
                </tr>
              </thead>
              <tbody>
                ${msg.chartData.map((row: any) => html`
                  <tr>
                    ${columns.map((col: string) => html`<td>${row[col] ?? ''}</td>`)}
                  </tr>
                `)}
              </tbody>
            </table>
          </div>
        </div>
      `;
    }

    return html`
      ${sqlDetails}
      ${widgetContent}
    `;
  }

  render() {
    return html`
      <header>
        <svg viewBox="0 0 24 24">
          <path d="M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2z"></path>
        </svg>
        <h3>AI Opportunity Chat</h3>
      </header>

      <div class="message-container">
        ${this.messages.map(msg => html`
          <div class="msg-bubble ${msg.sender}">
            <span>${msg.text}</span>
            ${msg.type === 'analytics' ? this.renderAnalyticsWidget(msg) : ''}
            ${msg.citations && msg.citations.length > 0 
              ? html`
                  <div class="citations-box">
                    ${msg.citations.map((c, i) => html`
                      <span class="citation-tag" @click=${() => this.openCitation(c.id)}>
                        📖 [${i + 1}] ${this.formatSenderName(c.sender)}
                      </span>
                    `)}
                  </div>
                ` 
              : ''}
          </div>
        `)}

        <!-- Stream rendering -->
        ${this.isGenerating && this.currentStreamedText
          ? html`
              <div class="msg-bubble assistant">
                <span>${this.currentStreamedText}</span>
              </div>
            `
          : ''}

        <!-- thinking dot loader -->
        ${this.isGenerating && !this.currentStreamedText
          ? html`
              <div class="msg-bubble assistant" style="width:70px;">
                <div class="typing-indicator">
                  <div class="dot"></div>
                  <div class="dot"></div>
                  <div class="dot"></div>
                </div>
              </div>
            `
          : ''}
      </div>

      <form @submit=${this.handleSend}>
        <input 
          type="text" 
          placeholder="Ask a question (e.g. who wants a delivery app?)" 
          .value=${this.inputValue}
          @input=${(e: any) => this.inputValue = e.target.value}
          ?disabled=${this.isGenerating}
        />
        <button type="submit" class="btn-send" title="Ask the AI assistant — it answers from your triaged emails and cites its sources" ?disabled=${this.isGenerating || !this.inputValue.trim()}>
          Send
        </button>
      </form>
    `;
  }
}
