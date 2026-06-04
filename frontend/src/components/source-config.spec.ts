import { describe, test, expect, beforeEach, afterEach, vi } from 'vitest';
import './source-config';
import { SourceConfig } from './source-config';

describe('source-config component', () => {
  let element: SourceConfig;

  const mockSources = [
    {
      id: 'src-1',
      name: 'Gmail Sync Main',
      source_type: 'gmail_api',
      config: { folder: 'INBOX' },
      is_active: true,
      last_sync_at: '2026-06-04T10:00:00Z',
      created_at: '2026-06-04T05:00:00Z'
    },
    {
      id: 'src-2',
      name: 'Archive IMAP',
      source_type: 'imap',
      config: { host: 'imap.mail.com', username: 'user@mail.com' },
      is_active: true,
      last_sync_at: null,
      created_at: '2026-06-04T06:00:00Z'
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
      send() {}
      close() {
        this.readyState = 3; // CLOSED
        if (this.onclose) this.onclose();
      }
    }
    (window as any).WebSocket = MockWebSocket as any;

    // Mock global fetch
    vi.stubGlobal('fetch', vi.fn().mockImplementation((url: string, options?: any) => {
      if (url.startsWith('/api/v1/sources/')) {
        if (options && options.method === 'POST') {
          return Promise.resolve({
            ok: true,
            json: () => Promise.resolve({
              id: 'new-src-id',
              name: 'Added Source',
              source_type: 'apple_mail',
              config: {},
              is_active: true,
              last_sync_at: null,
              created_at: new Date().toISOString()
            })
          });
        }
        return Promise.resolve({
          ok: true,
          json: () => Promise.resolve(mockSources)
        });
      }
      return Promise.reject(new Error('Unknown URL'));
    }));

    element = document.createElement('source-config') as SourceConfig;
    document.body.appendChild(element);
    await element.updateComplete;
  });

  afterEach(() => {
    document.body.removeChild(element);
    vi.restoreAllMocks();
  });

  test('renders heading and structure correctly', () => {
    const heading = element.shadowRoot?.querySelector('h1');
    expect(heading?.textContent).toBe('Data Ingestion Sources');
    
    const panelTitle = element.shadowRoot?.querySelector('.panel-title');
    expect(panelTitle?.textContent).toBe('Add New Ingestion Channel');
  });

  test('lists data sources correctly', async () => {
    // Wait for sources fetch and component re-render
    await new Promise(resolve => setTimeout(resolve, 50));
    await element.updateComplete;

    const cards = element.shadowRoot?.querySelectorAll('.source-card');
    expect(cards?.length).toBe(2);

    const firstCardName = cards?.[0].querySelector('.source-name');
    expect(firstCardName?.textContent).toBe('Gmail Sync Main');

    const secondCardName = cards?.[1].querySelector('.source-name');
    expect(secondCardName?.textContent).toBe('Archive IMAP');
  });

  test('form switches inputs based on source type selection', async () => {
    const select = element.shadowRoot?.querySelector('select') as HTMLSelectElement;
    expect(select).not.toBeNull();

    // Default should be gmail_api (contains google sign-in button)
    let googleBtn = element.shadowRoot?.querySelector('.btn-google');
    expect(googleBtn).not.toBeNull();

    // Select IMAP
    select.value = 'imap';
    select.dispatchEvent(new Event('change'));
    await element.updateComplete;

    // Google button should be gone and form fields should be visible
    googleBtn = element.shadowRoot?.querySelector('.btn-google');
    expect(googleBtn).toBeNull();

    const hostInput = element.shadowRoot?.querySelector('input[placeholder="imap.example.com"]');
    expect(hostInput).not.toBeNull();
  });
});
