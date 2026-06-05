import { LitElement, html, css } from 'lit';
import { customElement, state } from 'lit/decorators.js';
import { login } from '../auth';

@customElement('login-screen')
export class LoginScreen extends LitElement {
  @state() private email = '';
  @state() private password = '';
  @state() private error = '';
  @state() private loading = false;

  static styles = css`
    :host {
      display: flex;
      align-items: center;
      justify-content: center;
      min-height: 100vh;
      background: var(--bg-app, #f4f6fb);
      box-sizing: border-box;
      padding: 1rem;
    }
    .card {
      width: 100%;
      max-width: 380px;
      background: var(--bg-surface, #fff);
      border-radius: var(--radius-lg, 12px);
      box-shadow: var(--shadow-lg, 0 10px 30px rgba(0, 0, 0, 0.12));
      padding: 2rem;
      box-sizing: border-box;
    }
    .brand {
      font-size: 1.5rem;
      font-weight: 700;
      color: var(--color-primary, #2563eb);
      margin: 0 0 0.25rem;
    }
    .subtitle {
      color: var(--color-text-light, #6b7280);
      margin: 0 0 1.5rem;
      font-size: 0.9rem;
    }
    form {
      display: flex;
      flex-direction: column;
      gap: 1rem;
    }
    label {
      display: flex;
      flex-direction: column;
      gap: 0.35rem;
      font-size: 0.85rem;
      color: var(--color-text, #374151);
    }
    input {
      padding: 0.65rem 0.75rem;
      border: 1px solid var(--color-border, #d1d5db);
      border-radius: var(--radius-md, 8px);
      font-size: 0.95rem;
      box-sizing: border-box;
    }
    input:focus-visible {
      outline: 2px solid var(--color-primary, #2563eb);
      outline-offset: 1px;
    }
    button {
      margin-top: 0.5rem;
      padding: 0.7rem;
      background: var(--color-primary, #2563eb);
      color: #fff;
      border: none;
      border-radius: var(--radius-md, 8px);
      font-size: 0.95rem;
      font-weight: 600;
      cursor: pointer;
    }
    button:disabled {
      opacity: 0.6;
      cursor: not-allowed;
    }
    .error {
      background: var(--color-danger-glow, #fde8e8);
      color: var(--color-danger, #b91c1c);
      padding: 0.6rem 0.75rem;
      border-radius: var(--radius-md, 8px);
      font-size: 0.85rem;
    }
  `;

  private async onSubmit(e: Event) {
    e.preventDefault();
    this.error = '';
    this.loading = true;
    try {
      await login(this.email, this.password);
    } catch (err) {
      this.error = err instanceof Error ? err.message : 'Login failed';
    } finally {
      this.loading = false;
    }
  }

  render() {
    return html`
      <div class="card">
        <h1 class="brand">klarlens</h1>
        <p class="subtitle">Sign in to your opportunity intelligence dashboard</p>
        <form @submit=${this.onSubmit}>
          ${this.error ? html`<div class="error" role="alert">${this.error}</div>` : ''}
          <label>
            Email
            <input
              type="email"
              autocomplete="username"
              required
              .value=${this.email}
              @input=${(e: Event) => (this.email = (e.target as HTMLInputElement).value)}
            />
          </label>
          <label>
            Password
            <input
              type="password"
              autocomplete="current-password"
              required
              .value=${this.password}
              @input=${(e: Event) => (this.password = (e.target as HTMLInputElement).value)}
            />
          </label>
          <button type="submit" ?disabled=${this.loading}>
            ${this.loading ? 'Signing in…' : 'Sign in'}
          </button>
        </form>
      </div>
    `;
  }
}

declare global {
  interface HTMLElementTagNameMap {
    'login-screen': LoginScreen;
  }
}
