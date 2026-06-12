import { LitElement, html, css } from 'lit';
import { customElement, state } from 'lit/decorators.js';

interface LLMSettings {
  llm_mode: 'online' | 'hybrid' | 'local';
  llm_provider: 'gemini' | 'claude';
  claude_model: string;
  gemini_model: string;
  ollama_url: string;
  local_model: string;
  local_embedding_model: string;
  has_gemini_key: boolean;
  has_anthropic_key: boolean;
}

interface OllamaModelCheck {
  model: string;
  installed: boolean;
  hint: string | null;
}

const MODE_INFO: Record<string, string> = {
  online:
    'Evaluation and chat run in the cloud (pseudonymised text only). With Claude as provider, embeddings stay local.',
  hybrid: 'Embeddings stay on this machine (Ollama); evaluation and chat run in the cloud (pseudonymised).',
  local: 'Everything runs on this machine via Ollama. Nothing ever leaves it.',
};

@customElement('ai-settings')
export class AISettings extends LitElement {
  @state() private settings: LLMSettings | null = null;
  @state() private loading = true;
  @state() private saving = false;
  @state() private statusMsg = '';
  @state() private statusOk = true;

  // Write-only key inputs (never populated from the server)
  @state() private geminiKeyInput = '';
  @state() private anthropicKeyInput = '';

  @state() private ollamaTest: { ok: boolean; detail: string; models?: OllamaModelCheck[] } | null = null;
  @state() private cloudTest: { ok: boolean; detail: string } | null = null;
  @state() private testing = '';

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
      min-width: 0;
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

    input,
    select {
      background-color: var(--bg-app);
      border: 1px solid var(--border-color);
      color: var(--color-text-light);
      padding: 0.65rem 0.75rem;
      border-radius: var(--radius-sm);
      font-family: inherit;
      font-size: 0.85rem;
      min-width: 0;
    }

    input:focus,
    select:focus {
      outline: none;
      border-color: var(--color-primary);
    }

    .mode-option {
      display: flex;
      align-items: flex-start;
      gap: 0.6rem;
      border: 1px solid var(--border-color);
      border-radius: var(--radius-md);
      padding: 0.75rem;
      cursor: pointer;
      transition: var(--transition-fast);
    }

    .mode-option.active {
      border-color: var(--color-primary);
      background-color: rgba(99, 102, 241, 0.05);
    }

    .mode-option input[type='radio'] {
      width: 14px;
      height: 14px;
      margin-top: 2px;
      accent-color: var(--color-primary);
    }

    .mode-name {
      font-weight: 600;
      font-size: 0.85rem;
      color: var(--color-text-light);
    }

    .mode-desc {
      font-size: 0.75rem;
      color: var(--color-text-muted);
      margin-top: 0.15rem;
      line-height: 1.4;
    }

    .key-state {
      font-size: 0.7rem;
      color: var(--color-success);
      font-weight: 600;
    }

    .btn {
      padding: 0.65rem 1.25rem;
      border-radius: var(--radius-sm);
      font-weight: 600;
      font-size: 0.85rem;
      cursor: pointer;
      transition: var(--transition-fast);
      border: none;
      font-family: inherit;
    }

    .btn-primary {
      background-color: var(--color-primary);
      color: white;
    }

    .btn-primary:hover:not(:disabled) {
      background-color: var(--color-primary-hover);
    }

    .btn-primary:disabled {
      opacity: 0.6;
      cursor: not-allowed;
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

    .btn:focus-visible {
      outline: 2px solid var(--color-primary);
      outline-offset: 2px;
    }

    .status {
      font-size: 0.8rem;
      padding: 0.6rem 0.75rem;
      border-radius: var(--radius-md);
      border: 1px solid var(--color-success);
      color: var(--color-success);
      background-color: rgba(16, 185, 129, 0.07);
    }

    .status.error {
      border-color: var(--color-danger);
      color: var(--color-danger);
      background-color: rgba(239, 68, 68, 0.07);
    }

    .test-result {
      font-size: 0.75rem;
      line-height: 1.5;
      color: var(--color-text-muted);
    }

    .test-result .ok { color: var(--color-success); }
    .test-result .bad { color: var(--color-danger); }
    .test-result code {
      background: rgba(255, 255, 255, 0.06);
      padding: 1px 5px;
      border-radius: 4px;
    }

    @media (max-width: 768px) {
      :host {
        padding: 1rem;
        height: auto;
        overflow-y: auto;
        overflow-x: hidden;
      }
      .grid-container {
        grid-template-columns: 1fr;
      }
    }
  `;

  connectedCallback() {
    super.connectedCallback();
    this.fetchSettings();
  }

  async fetchSettings() {
    this.loading = true;
    try {
      const res = await fetch('/api/v1/settings/llm');
      if (res.ok) {
        this.settings = await res.json();
      }
    } catch (e) {
      console.error('Failed to load AI settings:', e);
    } finally {
      this.loading = false;
    }
  }

  private patch(partial: Partial<LLMSettings>) {
    if (this.settings) this.settings = { ...this.settings, ...partial };
  }

  async save() {
    if (!this.settings) return;
    this.saving = true;
    this.statusMsg = '';
    const body: Record<string, string> = {
      llm_mode: this.settings.llm_mode,
      llm_provider: this.settings.llm_provider,
      claude_model: this.settings.claude_model,
      gemini_model: this.settings.gemini_model,
      ollama_url: this.settings.ollama_url,
      local_model: this.settings.local_model,
      local_embedding_model: this.settings.local_embedding_model,
    };
    // Keys are write-only: only send when the user typed something
    if (this.geminiKeyInput.trim()) body.gemini_api_key = this.geminiKeyInput.trim();
    if (this.anthropicKeyInput.trim()) body.anthropic_api_key = this.anthropicKeyInput.trim();

    try {
      const res = await fetch('/api/v1/settings/llm', {
        method: 'PUT',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(body),
      });
      if (res.ok) {
        this.settings = await res.json();
        this.geminiKeyInput = '';
        this.anthropicKeyInput = '';
        this.statusOk = true;
        this.statusMsg = 'Settings saved — changes apply immediately (worker within seconds).';
      } else {
        const err = await res.json().catch(() => ({}));
        this.statusOk = false;
        this.statusMsg = `Save failed: ${JSON.stringify(err.detail ?? res.statusText)}`;
      }
    } catch (e) {
      this.statusOk = false;
      this.statusMsg = `Network error: ${e}`;
    } finally {
      this.saving = false;
    }
  }

  async testConnection(target: 'ollama' | 'gemini' | 'claude') {
    this.testing = target;
    try {
      const res = await fetch('/api/v1/settings/llm/test', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ target }),
      });
      const result = await res.json();
      if (target === 'ollama') this.ollamaTest = result;
      else this.cloudTest = result;
    } catch (e) {
      const failure = { ok: false, detail: `Request failed: ${e}` };
      if (target === 'ollama') this.ollamaTest = failure;
      else this.cloudTest = failure;
    } finally {
      this.testing = '';
    }
  }

  render() {
    if (this.loading || !this.settings) {
      return html`<header><h1>AI Settings</h1></header>
        <div role="status" style="color: var(--color-text-muted);">Loading settings...</div>`;
    }

    const s = this.settings;
    const showCloud = s.llm_mode !== 'local';
    const isClaude = s.llm_provider === 'claude';

    return html`
      <header>
        <h1>AI Settings</h1>
        <div class="subtitle">
          Choose where AI processing runs and manage provider credentials. Keys are stored encrypted and never displayed again.
        </div>
      </header>

      ${this.statusMsg
        ? html`<div class="status ${this.statusOk ? '' : 'error'}" role="status" style="margin-bottom: 1rem;">
            ${this.statusMsg}
          </div>`
        : ''}

      <div class="grid-container">
        <!-- Mode + cloud provider -->
        <div class="panel">
          <div class="panel-title">Processing Mode</div>

          ${(['online', 'hybrid', 'local'] as const).map(
            (mode) => html`
              <label class="mode-option ${s.llm_mode === mode ? 'active' : ''}">
                <input
                  type="radio"
                  name="llm_mode"
                  .checked=${s.llm_mode === mode}
                  @change=${() => this.patch({ llm_mode: mode })}
                />
                <span>
                  <span class="mode-name">${mode.charAt(0).toUpperCase() + mode.slice(1)}</span>
                  <div class="mode-desc">${MODE_INFO[mode]}</div>
                </span>
              </label>
            `
          )}

          ${showCloud
            ? html`
                <div class="form-group">
                  <label>Cloud Provider</label>
                  <select
                    .value=${s.llm_provider}
                    @change=${(e: Event) =>
                      this.patch({ llm_provider: (e.target as HTMLSelectElement).value as 'gemini' | 'claude' })}
                  >
                    <option value="gemini" ?selected=${!isClaude}>Google Gemini</option>
                    <option value="claude" ?selected=${isClaude}>Anthropic Claude</option>
                  </select>
                </div>

                ${isClaude
                  ? html`
                      <div class="form-group">
                        <label>Claude Model</label>
                        <input
                          type="text"
                          .value=${s.claude_model}
                          @input=${(e: InputEvent) => this.patch({ claude_model: (e.target as HTMLInputElement).value })}
                        />
                      </div>
                      <div class="form-group">
                        <label>
                          Anthropic API Key
                          ${s.has_anthropic_key ? html`<span class="key-state">— key saved ✓</span>` : ''}
                        </label>
                        <input
                          type="password"
                          autocomplete="off"
                          placeholder=${s.has_anthropic_key ? 'Enter new key to replace' : 'sk-ant-...'}
                          .value=${this.anthropicKeyInput}
                          @input=${(e: InputEvent) => (this.anthropicKeyInput = (e.target as HTMLInputElement).value)}
                        />
                      </div>
                    `
                  : html`
                      <div class="form-group">
                        <label>Gemini Model</label>
                        <input
                          type="text"
                          .value=${s.gemini_model}
                          @input=${(e: InputEvent) => this.patch({ gemini_model: (e.target as HTMLInputElement).value })}
                        />
                      </div>
                      <div class="form-group">
                        <label>
                          Gemini API Key
                          ${s.has_gemini_key ? html`<span class="key-state">— key saved ✓</span>` : ''}
                        </label>
                        <input
                          type="password"
                          autocomplete="off"
                          placeholder=${s.has_gemini_key ? 'Enter new key to replace' : 'AIza...'}
                          .value=${this.geminiKeyInput}
                          @input=${(e: InputEvent) => (this.geminiKeyInput = (e.target as HTMLInputElement).value)}
                        />
                      </div>
                    `}

                <button
                  class="btn btn-secondary"
                  title="Verify the saved ${isClaude ? 'Anthropic' : 'Gemini'} API key with a minimal request"
                  ?disabled=${this.testing !== ''}
                  @click=${() => this.testConnection(isClaude ? 'claude' : 'gemini')}
                >
                  ${this.testing && this.testing !== 'ollama' ? 'Testing…' : `Test ${isClaude ? 'Claude' : 'Gemini'} connection`}
                </button>
                ${this.cloudTest
                  ? html`<div class="test-result">
                      <span class=${this.cloudTest.ok ? 'ok' : 'bad'}>${this.cloudTest.ok ? '✓' : '✗'}</span>
                      ${this.cloudTest.detail}
                    </div>`
                  : ''}
              `
            : ''}
        </div>

        <!-- Ollama (local) -->
        <div class="panel">
          <div class="panel-title">Local Models (Ollama)</div>
          <div class="subtitle" style="margin-top: -0.5rem;">
            Runs on this machine — no API key, no data leaves the host. Used for everything in Local mode,
            and for embeddings in Hybrid and Claude modes.
          </div>

          <div class="form-group">
            <label>Ollama URL</label>
            <input
              type="text"
              .value=${s.ollama_url}
              @input=${(e: InputEvent) => this.patch({ ollama_url: (e.target as HTMLInputElement).value })}
            />
          </div>
          <div class="form-group">
            <label>Chat / Evaluation Model</label>
            <input
              type="text"
              .value=${s.local_model}
              @input=${(e: InputEvent) => this.patch({ local_model: (e.target as HTMLInputElement).value })}
            />
          </div>
          <div class="form-group">
            <label>Embedding Model</label>
            <input
              type="text"
              .value=${s.local_embedding_model}
              @input=${(e: InputEvent) => this.patch({ local_embedding_model: (e.target as HTMLInputElement).value })}
            />
          </div>

          <button
            class="btn btn-secondary"
            title="Check whether Ollama is reachable and the configured models are installed"
            ?disabled=${this.testing !== ''}
            @click=${() => this.testConnection('ollama')}
          >
            ${this.testing === 'ollama' ? 'Testing…' : 'Test Ollama connection'}
          </button>

          ${this.ollamaTest
            ? html`<div class="test-result">
                <div>
                  <span class=${this.ollamaTest.ok ? 'ok' : 'bad'}>${this.ollamaTest.ok ? '✓' : '✗'}</span>
                  ${this.ollamaTest.detail}
                </div>
                ${(this.ollamaTest.models ?? []).map(
                  (m) => html`
                    <div>
                      <span class=${m.installed ? 'ok' : 'bad'}>${m.installed ? '✓' : '✗'}</span>
                      ${m.model}
                      ${m.hint ? html` — run: <code>${m.hint}</code>` : ''}
                    </div>
                  `
                )}
              </div>`
            : ''}
        </div>
      </div>

      <div style="margin-top: 1.5rem;">
        <button
          class="btn btn-primary"
          title="Save all AI settings — applied immediately without a restart"
          ?disabled=${this.saving}
          @click=${this.save}
        >
          ${this.saving ? 'Saving…' : 'Save Settings'}
        </button>
      </div>
    `;
  }
}
