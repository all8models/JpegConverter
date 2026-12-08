/**
 * 프론트엔드 애플리케이션 진입점(Entry Point).
 *
 * - `index.html`의 `#root` 엘리먼트에 React 트리를 마운트한다.
 * - `React.StrictMode`를 활성화하여 개발 중 부수 효과(effect) 정리 누락이나
 *   안전하지 않은 상태 갱신을 조기에 감지한다.
 */
import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App';
import './styles/App.css';

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <App />
  </React.StrictMode>,
);
