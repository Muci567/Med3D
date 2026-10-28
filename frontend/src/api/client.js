import axios from 'axios'

// Vite and Nginx forward /api to the backend on their respective hosts.
export const api = axios.create({ baseURL: '/api' })

export function errorMessage(error) {
  const detail = error.response?.data?.detail
  if (Array.isArray(detail)) return detail.map((item) => item.msg).join('；')
  return typeof detail === 'string' ? detail : error.message || '请求失败，请检查后端服务。'
}
