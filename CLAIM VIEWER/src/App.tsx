import React from 'react';
import { BrowserRouter as Router, Routes, Route } from 'react-router-dom';
import './styles/App.css';
import ClaimList from './pages/ClaimList';
import ClaimDetail from './pages/ClaimDetail';
import Header from './components/Header';

function App() {
  return (
    <Router>
      <div className="App">
        <Header />
        <Routes>
          <Route path="/" element={<ClaimList />} />
          <Route path="/claim/:id" element={<ClaimDetail />} />
        </Routes>
      </div>
    </Router>
  );
}

export default App;