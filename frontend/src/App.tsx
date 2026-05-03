import React, { useEffect } from 'react';
import { Routes, Route, Navigate, useNavigate, useLocation } from 'react-router-dom';
import { Layout, message } from 'antd';
import { useAuthStore } from '@/stores/authStore';
import LoginPage from '@/pages/LoginPage';
import RegisterPage from '@/pages/RegisterPage';
import MainLayout from '@/components/layout/MainLayout';
import DashboardPage from '@/pages/DashboardPage';
import KnowledgePage from '@/pages/KnowledgePage';
import KnowledgeDetailPage from '@/pages/KnowledgeDetailPage';
import CrawlerPage from '@/pages/CrawlerPage';
import RAGSearchPage from '@/pages/RAGSearchPage';
import ReviewPage from '@/pages/ReviewPage';
import MindMapPage from '@/pages/MindMapPage';
import ProfilePage from '@/pages/ProfilePage';

const { Content } = Layout;

const ProtectedRoute: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const { isAuthenticated } = useAuthStore();
  const location = useLocation();

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location }} replace />;
  }

  return <>{children}</>;
};

const App: React.FC = () => {
  const { isAuthenticated, checkAuth } = useAuthStore();
  const navigate = useNavigate();
  const location = useLocation();

  useEffect(() => {
    checkAuth();
  }, [checkAuth]);

  useEffect(() => {
    if (isAuthenticated && (location.pathname === '/login' || location.pathname === '/register')) {
      navigate('/dashboard');
    }
  }, [isAuthenticated, location.pathname, navigate]);

  const handleLoginSuccess = () => {
    const from = (location.state as { from?: { pathname: string } })?.from?.pathname || '/dashboard';
    navigate(from);
    message.success('登录成功');
  };

  return (
    <Routes>
      <Route path="/login" element={<LoginPage onSuccess={handleLoginSuccess} />} />
      <Route path="/register" element={<RegisterPage onSuccess={() => navigate('/login')} />} />
      <Route
        path="/*"
        element={
          <ProtectedRoute>
            <MainLayout>
              <Content style={{ margin: '24px', padding: '24px', background: '#fff', borderRadius: 8, minHeight: 'calc(100vh - 112px)' }}>
                <Routes>
                  <Route path="/" element={<Navigate to="/dashboard" replace />} />
                  <Route path="/dashboard" element={<DashboardPage />} />
                  <Route path="/knowledge" element={<KnowledgePage />} />
                  <Route path="/knowledge/:id" element={<KnowledgeDetailPage />} />
                  <Route path="/crawler" element={<CrawlerPage />} />
                  <Route path="/rag-search" element={<RAGSearchPage />} />
                  <Route path="/review" element={<ReviewPage />} />
                  <Route path="/mindmap" element={<MindMapPage />} />
                  <Route path="/profile" element={<ProfilePage />} />
                </Routes>
              </Content>
            </MainLayout>
          </ProtectedRoute>
        }
      />
    </Routes>
  );
};

export default App;
