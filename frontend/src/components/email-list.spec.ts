import { describe, test, expect, beforeEach, afterEach, vi } from 'vitest';
import './email-list';
import { EmailList } from './email-list';

describe('email-list component', () => {
  let element: EmailList;

  const mockEmails = [
    {
      id: '1',
      thread_id: 'thread-1',
      subject: 'Custom Web Design Proposal',
      sender: 'Alice <alice@example.com>',
      sent_at: '2026-06-04T08:00:00Z',
      category: 'Project Proposal / Lead',
      is_business_opportunity: true,
      urgency: 4,
      summary: 'Wants a proposal.',
      reviewed: false
    },
    {
      id: '2',
      thread_id: 'thread-2',
      subject: 'Newsletter June',
      sender: 'Tech Digest <newsletter@example.com>',
      sent_at: '2026-06-04T07:00:00Z',
      category: 'Newsletter / Digest',
      is_business_opportunity: false,
      urgency: 1,
      summary: 'Tech newsletter.',
      reviewed: false
    }
  ];

  beforeEach(async () => {
    // Mock global WebSocket
    class MockWebSocket {
      url: string;
      readyState: number = 0; // CONNECTING
      onopen: (() => void) | null = null;
      onclose: (() => void) | null = null;
      onerror: (() => void) | null = null;
      onmessage: ((ev: any) => void) | null = null;

      constructor(url: string) {
        this.url = url;
        setTimeout(() => {
          this.readyState = 1; // OPEN
          if (this.onopen) this.onopen();
        }, 0);
      }
      send(data: string) {}
      close() {
        this.readyState = 3; // CLOSED
        if (this.onclose) this.onclose();
      }
    }
    global.WebSocket = MockWebSocket as any;

    // Mock global fetch
    global.fetch = vi.fn().mockImplementation((url: string) => {
      if (url.includes('/api/v1/emails/')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve(mockEmails),
        } as Response);
      }
      if (url.includes('/api/v1/metrics/summary')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve({ total_opportunities: 2, average_urgency: 2.5 }),
        } as Response);
      }
      if (url.includes('/api/v1/metrics/categories')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve([]),
        } as Response);
      }
      if (url.includes('/api/v1/metrics/opportunities-trend')) {
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve([]),
        } as Response);
      }
      return Promise.reject(new Error(`Unhandled fetch url: ${url}`));
    });

    element = document.createElement('email-list') as EmailList;
    document.body.appendChild(element);
    await element.updateComplete;
  });

  afterEach(() => {
    element.remove();
    vi.restoreAllMocks();
  });

  test('renders email list correctly and fetches data', async () => {
    expect(global.fetch).toHaveBeenCalled();
    // Allow macro task queue to resolve async fetch and state update
    await new Promise((resolve) => setTimeout(resolve, 50));
    await element.updateComplete;

    const shadowRoot = element.shadowRoot!;
    
    // Check header
    expect(shadowRoot.querySelector('h1')?.textContent).toBe('Triage Inbox');
    
    // Check rendering of emails in cards
    const cards = shadowRoot.querySelectorAll('.email-card');
    expect(cards.length).toBe(mockEmails.length);
    
    const content = shadowRoot.innerHTML;
    expect(content).toContain('Custom Web Design Proposal');
    expect(content).toContain('Newsletter June');
  });

  test('fires email-selected event on card click', async () => {
    await new Promise((resolve) => setTimeout(resolve, 50));
    await element.updateComplete;

    const shadowRoot = element.shadowRoot!;
    const card = shadowRoot.querySelector('.email-card') as HTMLElement;
    expect(card).not.toBeNull();
    
    let eventDetail: any = null;
    element.addEventListener('email-selected', (e: any) => {
      eventDetail = e.detail;
    });

    card.click();
    expect(eventDetail).not.toBeNull();
    expect(eventDetail.id).toBe('1');
  });

  test('filters toggles selection styles', async () => {
    await new Promise((resolve) => setTimeout(resolve, 50));
    await element.updateComplete;

    const shadowRoot = element.shadowRoot!;
    const filterButtons = shadowRoot.querySelectorAll('.filter-bar button.filter-btn');
    
    // Default selected filter should be Opportunities
    expect(filterButtons[0].classList.contains('active')).toBe(true);
    
    // Click "All Inbox"
    const allInboxBtn = filterButtons[1] as HTMLButtonElement;
    allInboxBtn.click();
    
    await element.updateComplete;
    expect(filterButtons[0].classList.contains('active')).toBe(false);
    expect(filterButtons[1].classList.contains('active')).toBe(true);
  });
});
