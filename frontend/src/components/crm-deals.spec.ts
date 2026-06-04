import { describe, test, expect, beforeEach, afterEach, vi } from 'vitest';
import './crm-deals';
import { CRMDeals } from './crm-deals';

describe('crm-deals component', () => {
  let element: CRMDeals;

  const mockDeals = [
    {
      id: 'deal-1',
      title: 'Shopify Rebuild',
      company: 'Sporty GmbH',
      contact_name: 'Peter Schmidt',
      deal_value: 45000.0,
      deal_stage: 'Proposal',
      category: 'Project Proposal / Lead',
      is_business_opportunity: true,
      urgency: 4,
      summary: 'Shopify migration.',
      reviewed: false,
      created_at: '2026-06-04T08:00:00Z'
    }
  ];

  const mockMetrics = {
    total_deals: 1,
    total_value: 45000.0,
    total_opportunities: 1,
    opportunity_value: 45000.0,
    average_urgency: 4.0
  };

  beforeEach(async () => {
    window.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/v1/crm/deals/')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve(mockDeals),
        } as Response);
      }
      if (url.includes('/api/v1/crm/metrics/summary')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve(mockMetrics),
        } as Response);
      }
      return Promise.reject(new Error(`Unhandled fetch url: ${url}`));
    });

    element = document.createElement('crm-deals') as CRMDeals;
    document.body.appendChild(element);
    await element.updateComplete;
  });

  afterEach(() => {
    element.remove();
    vi.restoreAllMocks();
  });

  test('renders crm deals list and metrics correctly', async () => {
    expect(window.fetch).toHaveBeenCalled();
    await new Promise((resolve) => setTimeout(resolve, 50));
    await element.updateComplete;

    const shadowRoot = element.shadowRoot!;
    
    // Check header
    expect(shadowRoot.querySelector('h1')?.textContent).toBe('CRM Pipeline Curated Pool');
    
    // Check metrics values
    const metricsValues = shadowRoot.querySelectorAll('.metric-value');
    expect(metricsValues[0].textContent).toBe('1'); // total deals
    
    // Check list item
    expect(shadowRoot.innerHTML).toContain('Sporty GmbH');
    expect(shadowRoot.innerHTML).toContain('Shopify Rebuild');
  });
});
