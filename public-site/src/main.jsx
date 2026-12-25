import React from 'react';
import ReactDOM from 'react-dom/client';
import App from './App.jsx';
import SiteAccessGate from './components/SiteAccessGate.jsx';
import './index.css';

const telegramMiniApp = /^\/tg\/?$/.test(window.location.pathname);

ReactDOM.createRoot(document.getElementById('root')).render(
  <React.StrictMode>
    {telegramMiniApp
      ? <App telegramMiniApp />
      : <SiteAccessGate><App /></SiteAccessGate>}
  </React.StrictMode>
);
