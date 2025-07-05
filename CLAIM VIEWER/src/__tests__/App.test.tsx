import React from 'react';
import { render, screen } from '@testing-library/react';
import App from '../App';

test('renders claim viewer header', () => {
  render(<App />);
  const linkElement = screen.getByText(/claim viewer/i);
  expect(linkElement).toBeInTheDocument();
});