const BASE = import.meta.env.VITE_API_BASE || ''

async function request(path, options = {}) {
  const res = await fetch(BASE + path, options)
  if (!res.ok) {
    let detail = res.statusText
    try {
      detail = (await res.json()).detail || detail
    } catch { /* not json */ }
    throw new Error(detail)
  }
  return res.json()
}

export const api = {
  health: () => request('/api/health'),
  samples: () => request('/api/samples'),
  runs: () => request('/api/runs'),
  run: (id) => request(`/api/runs/${id}`),
  stats: () => request('/api/stats'),
  purchaseOrders: () => request('/api/purchase-orders'),
  runSample: (id) => request(`/api/runs/sample/${id}`, { method: 'POST' }),
  upload: (file) => {
    const fd = new FormData()
    fd.append('file', file)
    return request('/api/runs', { method: 'POST', body: fd })
  },
  review: (id, body) =>
    request(`/api/runs/${id}/review`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
    }),
  reset: () => request('/api/admin/reset', { method: 'POST' }),
  eventsUrl: (id) => `${BASE}/api/runs/${id}/events`,
  fileUrl: (id) => `${BASE}/api/runs/${id}/file`,
  sampleFileUrl: (id) => `${BASE}/api/samples/${id}/file`,
}
