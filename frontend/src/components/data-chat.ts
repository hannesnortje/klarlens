import { LitElement, html, css } from 'lit';
import { customElement, state } from 'lit/decorators.js';

interface MessageCitation {
  id: string;
  subject: string;
  sender: string;
}

interface ChatMessage {
  sender: 'user' | 'assistant';
  text: string;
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
    const wsUrl = `${proto}//${loc.host}/ws/chat`;

    this.ws = new WebSocket(wsUrl);

    this.ws.onmessage = (event) => {
      try {
        const payload = JSON.parse(event.data);
        
        if (payload.event === 'token') {
          this.currentStreamedText += payload.text;
          this.requestUpdate();
          this.scrollToBottom();
        } else if (payload.event === 'done') {
          this.isGenerating = false;
          this.currentCitations = payload.citations || [];
          
          // Commit streamed message to list
          this.messages = [
            ...this.messages,
            {
              sender: 'assistant',
              text: this.currentStreamedText,
              citations: this.currentCitations
            }
          ];
          
          // Reset temp states
          this.currentStreamedText = '';
          this.currentCitations = [];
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
        <button type="submit" class="btn-send" ?disabled=${this.isGenerating || !this.inputValue.trim()}>
          Send
        </button>
      </form>
    `;
  }
}
