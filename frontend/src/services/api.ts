import axios, { AxiosInstance, InternalAxiosRequestConfig } from 'axios';
import { useAuthStore } from '@/stores/authStore';

const api: AxiosInstance = axios.create({
  baseURL: '',
  timeout: 30000,
  headers: {
    'Content-Type': 'application/json',
  },
});

api.interceptors.request.use(
  (config: InternalAxiosRequestConfig) => {
    const { token } = useAuthStore.getState();
    if (token && config.headers) {
      config.headers.Authorization = `Bearer ${token}`;
    }
    return config;
  },
  (error) => {
    return Promise.reject(error);
  }
);

api.interceptors.response.use(
  (response) => {
    return response;
  },
  (error) => {
    if (error.response?.status === 401) {
      const { logout } = useAuthStore.getState();
      logout();
      window.location.href = '/login';
    }
    return Promise.reject(error);
  }
);

export default api;

export const knowledgeApi = {
  getList: (params?: {
    skip?: number;
    limit?: number;
    search?: string;
    tag?: string;
    category?: string;
    is_processed?: boolean;
  }) => api.get('/api/knowledge', { params }),

  getById: (id: string) => api.get(`/api/knowledge/${id}`),

  create: (data: {
    title: string;
    content: string;
    content_type?: string;
    source_url?: string;
    source_type?: string;
    tags?: string[];
    categories?: string[];
  }) => api.post('/api/knowledge', data),

  update: (id: string, data: {
    title?: string;
    content?: string;
    tags?: string[];
    categories?: string[];
  }) => api.put(`/api/knowledge/${id}`, data),

  delete: (id: string) => api.delete(`/api/knowledge/${id}`),
};

export const crawlerApi = {
  startCrawl: (data: {
    url: string;
    keywords?: string[];
    max_depth?: number;
  }) => api.post('/api/crawler/start', data),

  getTasks: (params?: {
    skip?: number;
    limit?: number;
    status?: string;
  }) => api.get('/api/crawler/tasks', { params }),

  getTask: (taskId: string) => api.get(`/api/crawler/tasks/${taskId}`),

  getProgress: (taskId: string) => api.get(`/api/crawler/tasks/${taskId}/progress`),

  crawlSingle: (url: string) => api.post('/api/crawler/single-url', null, { params: { url } }),
};

export const ragApi = {
  search: (data: {
    query: string;
    top_k?: number;
    include_content?: boolean;
    rerank?: boolean;
  }) => api.post('/api/rag/search', data),

  bidirectionalSearch: (data: {
    query: string;
    top_k?: number;
    include_content?: boolean;
    rerank?: boolean;
  }) => api.post('/api/rag/bidirectional-search', data),

  chat: (params: {
    query: string;
    conversation_history?: any[];
  }) => api.post('/api/rag/chat', null, { params }),

  getStats: () => api.get('/api/rag/collection-stats'),
};

export const reviewApi = {
  getDue: (params?: { limit?: number }) => api.get('/api/review/due', { params }),

  startSession: (data: {
    knowledge_item_id: string;
    review_type?: string;
  }) => api.post('/api/review/start', data),

  submitAnswer: (data: {
    session_id: string;
    user_answer: string;
    confidence_score?: number;
    time_spent_seconds?: number;
  }) => api.post('/api/review/submit', data),

  getHistory: (params?: {
    skip?: number;
    limit?: number;
  }) => api.get('/api/review/history', { params }),

  getStats: () => api.get('/api/review/stats'),
};

export const mindmapApi = {
  generate: (data: {
    title: string;
    description?: string;
    source_knowledge_item_ids?: string[];
    keywords?: string[];
  }) => api.post('/api/mindmap/generate', data),

  fromKnowledgeItems: (itemIds: string[], title?: string) =>
    api.post('/api/mindmap/from-knowledge-items', itemIds, { params: { title } }),

  getList: (params?: {
    skip?: number;
    limit?: number;
  }) => api.get('/api/mindmap', { params }),

  getById: (id: string) => api.get(`/api/mindmap/${id}`),

  delete: (id: string) => api.delete(`/api/mindmap/${id}`),

  regenerate: (id: string) => api.post(`/api/mindmap/${id}/regenerate`),
};

export const userApi = {
  getProfile: () => api.get('/api/users/profile'),

  getCognitiveProfile: () => api.get('/api/users/cognitive-profile'),

  updateCognitiveProfile: (data: {
    known_topics?: string[];
    unknown_topics?: string[];
    topic_proficiency?: Record<string, number>;
    learning_speed?: number;
    memory_strength?: number;
    preferred_learning_styles?: string[];
  }) => api.put('/api/users/cognitive-profile', data),

  analyzeCognitiveBoundary: () => api.post('/api/users/analyze-cognitive-boundary'),

  getLearningStats: () => api.get('/api/users/learning-stats'),
};
