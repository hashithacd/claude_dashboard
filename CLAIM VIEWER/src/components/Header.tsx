import React from 'react';
import { Link } from 'react-router-dom';

const Header: React.FC = () => {
  return (
    <header className="header">
      <div className="container">
        <Link to="/" className="logo">
          <h1>Claim Viewer</h1>
        </Link>
        <nav>
          <Link to="/">Claims</Link>
        </nav>
      </div>
    </header>
  );
};

export default Header;