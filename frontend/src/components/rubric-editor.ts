import { LitElement, html, css } from 'lit';
import { customElement, state } from 'lit/decorators.js';

interface RubricCategory {
  name: string;
  description: string;
}

interface Rubric {
  id: string;
  name: string;
  categories: RubricCategory[];
  opportunity_definition: string;
  is_active: boolean;
  created_at: string;
}

@customElement('rubric-editor')
export class RubricEditor extends LitElement {
  @state() private rubrics: Rubric[] = [];
  @state() private showNewForm = false;
  @state() private loading = false;

  // New Rubric Form state
  @state() private formName = '';
  @state() private formDefinition = 'An email is a project opportunity if it is from a prospective or existing client asking for a price estimate, proposal, project scope discussion, or outlining a concrete request for software development, IT services, design, or engineering work. B2B cooperation proposals also count.';
  @state() private formCategories: RubricCategory[] = [
    { name: 'Project Proposal / Lead', description: 'Requests for quotes (RFQs), invitations to bid, partnership proposals, or clients asking to discuss new development projects.' },
    { name: 'Existing Client / Query', description: 'Emails from active clients asking about current projects, deadlines, support issues, invoices, or billing queries.' },
    { name: 'Newsletter / Digest', description: 'Promotional digests, tech blogs, weekly summaries, or automatic marketing spam.' },
    { name: 'Spam / Recruiter', description: 'Unsolicited cold outreach, recruitment services, advertising, or automated bot notifications.' }
  ];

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

    .btn-create {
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

    .btn-create:hover {
      opacity: 0.9;
    }

    /* Rubric Card Grid */
    .rubrics-grid {
      display: grid;
      /* min(400px, 100%): cards never force the grid wider than the viewport */
      grid-template-columns: repeat(auto-fill, minmax(min(400px, 100%), 1fr));
      gap: 1.5rem;
    }

    .rubric-card {
      background-color: var(--bg-surface);
      border: 1px solid var(--border-color);
      border-radius: var(--radius-lg);
      padding: 1.5rem;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      gap: 1.25rem;
      position: relative;
    }

    .rubric-card.active {
      border-color: var(--color-secondary);
      box-shadow: 0 0 12px rgba(6, 182, 212, 0.1);
    }

    .active-badge {
      position: absolute;
      top: 1rem;
      right: 1rem;
      background-color: var(--color-secondary-glow);
      color: var(--color-secondary);
      border: 1px solid rgba(6, 182, 212, 0.3);
      font-size: 0.65rem;
      font-weight: 700;
      padding: 2px 8px;
      border-radius: 20px;
      text-transform: uppercase;
    }

    .rubric-name {
      font-size: 1.15rem;
      font-weight: 700;
      color: var(--color-text-light);
    }

    .section-title {
      font-size: 0.75rem;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.5px;
      color: var(--color-text-muted);
      margin-bottom: 0.5rem;
    }

    .definition-text {
      font-size: 0.85rem;
      color: var(--color-text);
      line-height: 1.5;
      background-color: rgba(0, 0, 0, 0.15);
      border-radius: var(--radius-sm);
      padding: 0.75rem;
      border: 1px solid var(--border-color);
    }

    .categories-list {
      display: flex;
      flex-direction: column;
      gap: 0.5rem;
    }

    .category-item {
      display: flex;
      flex-direction: column;
      gap: 0.15rem;
      font-size: 0.8rem;
    }

    .category-name {
      font-weight: 600;
      color: var(--color-primary);
    }

    .category-desc {
      color: var(--color-text-muted);
    }

    .btn-activate {
      width: 100%;
      background-color: transparent;
      border: 1px solid var(--border-color);
      color: var(--color-text-muted);
      padding: 0.6rem;
      font-weight: 600;
      border-radius: var(--radius-sm);
      cursor: pointer;
      font-size: 0.8rem;
      transition: var(--transition-fast);
    }

    .btn-activate:hover {
      border-color: var(--color-secondary);
      color: var(--color-secondary);
      background-color: var(--color-secondary-glow);
    }

    /* Modal Form Styles */
    .modal-backdrop {
      position: fixed;
      top: 0;
      left: 0;
      width: 100vw;
      height: 100vh;
      background-color: rgba(0, 0, 0, 0.8);
      display: flex;
      align-items: center;
      justify-content: center;
      z-index: 1000;
    }

    .modal-content {
      background-color: var(--bg-sidebar);
      border: 1px solid var(--border-color);
      border-radius: var(--radius-lg);
      padding: 2rem;
      width: 90%;
      max-width: 600px;
      max-height: 90vh;
      overflow-y: auto;
      display: flex;
      flex-direction: column;
      gap: 1.25rem;
      box-shadow: var(--shadow-lg);
    }

    .form-group {
      display: flex;
      flex-direction: column;
      gap: 0.5rem;
    }

    label {
      font-size: 0.8rem;
      font-weight: 600;
      color: var(--color-text);
      text-transform: uppercase;
      letter-spacing: 0.5px;
    }

    input, textarea {
      background-color: var(--bg-surface);
      border: 1px solid var(--border-color);
      color: var(--color-text-light);
      padding: 0.75rem;
      border-radius: var(--radius-sm);
      font-family: inherit;
      font-size: 0.85rem;
    }

    input:focus, textarea:focus {
      outline: none;
      border-color: var(--color-primary);
      box-shadow: 0 0 0 2px var(--color-primary-glow);
    }

    textarea {
      resize: vertical;
      min-height: 80px;
    }

    .modal-buttons {
      display: flex;
      justify-content: flex-end;
      gap: 0.75rem;
      margin-top: 1rem;
    }

    .btn-secondary {
      background: none;
      border: 1px solid var(--border-color);
      color: var(--color-text-muted);
      padding: 0.65rem 1.25rem;
      font-weight: 600;
      border-radius: var(--radius-sm);
      cursor: pointer;
      font-size: 0.85rem;
      transition: var(--transition-fast);
    }

    .btn-secondary:hover {
      border-color: var(--border-color-hover);
      color: var(--color-text);
    }

    /* Category Fields Row */
    .cat-fields {
      display: grid;
      grid-template-columns: 150px 1fr auto;
      gap: 0.5rem;
      align-items: center;
    }

    .btn-remove-cat {
      background: none;
      border: none;
      color: var(--color-danger);
      cursor: pointer;
      font-size: 1.25rem;
      padding: 0.5rem;
    }
  `;

  connectedCallback() {
    super.connectedCallback();
    this.fetchRubrics();
  }

  async fetchRubrics() {
    this.loading = true;
    try {
      const response = await fetch('/api/v1/rubrics/');
      if (response.ok) {
        this.rubrics = await response.json();
      }
    } catch (e) {
      console.error("Failed to load rubrics:", e);
    } finally {
      this.loading = false;
    }
  }

  private async activateRubric(id: string) {
    try {
      const response = await fetch(`/api/v1/rubrics/${id}/activate`, {
        method: 'PUT'
      });
      if (response.ok) {
        await this.fetchRubrics();
        // Dispatch alert refresh
        window.dispatchEvent(new CustomEvent('inbox-refresh', { bubbles: true }));
      }
    } catch (e) {
      console.error("Failed to activate rubric:", e);
    }
  }

  private addFormCategory() {
    this.formCategories = [...this.formCategories, { name: '', description: '' }];
  }

  private removeFormCategory(idx: number) {
    this.formCategories = this.formCategories.filter((_, i) => i !== idx);
  }

  private handleCategoryChange(idx: number, field: 'name' | 'description', val: string) {
    const copy = [...this.formCategories];
    copy[idx][field] = val;
    this.formCategories = copy;
  }

  private async handleSubmit(e: Event) {
    e.preventDefault();
    if (!this.formName || !this.formName.trim()) {
      alert("Please enter a rubric name.");
      return;
    }

    try {
      const response = await fetch('/api/v1/rubrics/', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          name: this.formName,
          categories: this.formCategories.filter(c => c.name.trim() !== ''),
          opportunity_definition: this.formDefinition
        })
      });

      if (response.ok) {
        this.showNewForm = false;
        // Reset form inputs
        this.formName = '';
        await this.fetchRubrics();
      } else {
        const error = await response.json();
        alert(`Error: ${error.detail}`);
      }
    } catch (err) {
      console.error("Submit failed:", err);
    }
  }

  render() {
    return html`
      <header>
        <div>
          <h1>Rubrics Configuration</h1>
          <div class="subtitle">Define categorization scopes and scoring directives for Stage B evaluation</div>
        </div>
        <button class="btn-create" title="Create a new classification rubric — categories and scoring rules the AI uses to evaluate emails" @click=${() => this.showNewForm = true}>New Rubric Schema</button>
      </header>

      ${this.loading 
        ? html`<div style="color:var(--color-text-muted);">Loading configurations...</div>`
        : html`
            <div class="rubrics-grid">
              ${this.rubrics.map(rubric => html`
                <div class="rubric-card ${rubric.is_active ? 'active' : ''}">
                  ${rubric.is_active 
                    ? html`<span class="active-badge">Active Engine</span>` 
                    : ''}
                  
                  <div class="rubric-name">${rubric.name}</div>
                  
                  <div>
                    <div class="section-title">Opportunity Scoring Rule</div>
                    <div class="definition-text">${rubric.opportunity_definition}</div>
                  </div>

                  <div>
                    <div class="section-title">Categorization Categories</div>
                    <div class="categories-list">
                      ${rubric.categories.map(cat => html`
                        <div class="category-item">
                          <span class="category-name">${cat.name}</span>
                          <span class="category-desc">${cat.description}</span>
                        </div>
                      `)}
                    </div>
                  </div>

                  ${!rubric.is_active 
                    ? html`
                        <button class="btn-activate" title="Make this the rubric used for all new AI email evaluations (deactivates the current one)" @click=${() => this.activateRubric(rubric.id)}>
                          Activate this Rubric Schema
                        </button>
                      ` 
                    : html`<div style="text-align:center; font-size:0.75rem; color:var(--color-secondary); font-weight:600;">Currently running Stage B evaluations</div>`}
                </div>
              `)}
            </div>
          `}

      <!-- Create Form Modal -->
      ${this.showNewForm 
        ? html`
            <div class="modal-backdrop">
              <div class="modal-content">
                <h2 style="color:var(--color-text-light); border-bottom:1px solid var(--border-color); padding-bottom:0.75rem;">
                  Create Rubric Schema
                </h2>

                <form @submit=${this.handleSubmit} style="display:flex; flex-direction:column; gap:1.25rem;">
                  <div class="form-group">
                    <label>Schema Name</label>
                    <input 
                      type="text" 
                      placeholder="e.g. Sales Backlog Rubric" 
                      .value=${this.formName}
                      @input=${(e: any) => this.formName = e.target.value}
                    />
                  </div>

                  <div class="form-group">
                    <label>Opportunity Criteria Definition Prompt</label>
                    <textarea 
                      rows="4"
                      @input=${(e: any) => this.formDefinition = e.target.value}
                      .value=${this.formDefinition}
                    ></textarea>
                  </div>

                  <div class="form-group">
                    <div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:0.5rem;">
                      <label>Active Categories</label>
                      <button
                        type="button"
                        class="btn-secondary"
                        style="padding:0.25rem 0.5rem; font-size:0.7rem;"
                        title="Add another category the AI can classify emails into"
                        @click=${this.addFormCategory}
                      >
                        + Add Category
                      </button>
                    </div>
                    
                    <div style="display:flex; flex-direction:column; gap:0.5rem;">
                      ${this.formCategories.map((cat, idx) => html`
                        <div class="cat-fields">
                          <input 
                            type="text" 
                            placeholder="Category Name" 
                            .value=${cat.name}
                            @input=${(e: any) => this.handleCategoryChange(idx, 'name', e.target.value)}
                          />
                          <input 
                            type="text" 
                            placeholder="Categorization Description Guidelines" 
                            .value=${cat.description}
                            @input=${(e: any) => this.handleCategoryChange(idx, 'description', e.target.value)}
                          />
                          <button
                            type="button"
                            class="btn-remove-cat"
                            title="Remove this category"
                            aria-label="Remove this category"
                            @click=${() => this.removeFormCategory(idx)}
                          >
                            &times;
                          </button>
                        </div>
                      `)}
                    </div>
                  </div>

                  <div class="modal-buttons">
                    <button
                      type="button"
                      class="btn-secondary"
                      title="Discard this rubric and close the form"
                      @click=${() => this.showNewForm = false}
                    >
                      Cancel
                    </button>
                    <button type="submit" class="btn-create" title="Save this rubric schema (activate it separately to put it in use)">Save Rubric</button>
                  </div>
                </form>
              </div>
            </div>
          ` 
        : ''}
    `;
  }
}
