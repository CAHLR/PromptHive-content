import React, { useEffect, useState } from 'react';
import { Alert, Button, Container, Spinner } from 'react-bootstrap';
import { CLOUD_ONLY } from '../config';
import { useLocation } from 'react-router-dom';
import { getSession, signOut } from '../services/courseMaterialsService';
import { AUTH_REQUIRED_EVENT } from '../services/instructorAuth.mjs';
import InstructorSignIn from './CourseMaterials/InstructorSignIn';
import NavHeader from './Header/NavHeader';

// Cloud routes share one token, with a narrower scope for shared-password authors.
export default function InstructorAccess({ children }) {
  const { pathname } = useLocation();
  const [identity, setIdentity] = useState(null);
  const [signOutError, setSignOutError] = useState('');
  const [status, setStatus] = useState(CLOUD_ONLY ? 'checking' : 'ready');
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    if (!CLOUD_ONLY) return;
    const controller = new AbortController();
    getSession(controller.signal).then(value => {
      if (!controller.signal.aborted) {
        setIdentity(value);
        setStatus(value.authenticated ? 'ready' : 'signed-out');
      }
    }).catch(reason => {
      if (controller.signal.aborted) return;
      setError(reason.message); setStatus(reason.status === 401 ? 'signed-out' : 'error');
    });
    const expired = () => setStatus('signed-out');
    window.addEventListener(AUTH_REQUIRED_EVENT, expired);
    return () => { controller.abort(); window.removeEventListener(AUTH_REQUIRED_EVENT, expired); };
  }, [attempt]);
  async function leaveAuthorSession() {
    setSignOutError('');
    try {
      await signOut();
      setIdentity(null);
      setStatus('signed-out');
    } catch (reason) {
      setSignOutError(reason.message);
    }
  }
  if (status === 'ready') {
    if (identity?.scope !== 'author') return children;
    if (pathname === '/') return <>
      <div className="d-flex align-items-center justify-content-end gap-2 px-3 py-1">
        <span>{identity.email}</span>
        <Button size="sm" variant="outline-secondary" onClick={leaveAuthorSession}>Sign out</Button>
      </div>
      {signOutError && <Alert variant="danger">{signOutError}</Alert>}
      {children}
    </>;
    return <><NavHeader /><Container className="py-4">
      <Alert variant="info">This page requires an instructor account.</Alert>
      {signOutError && <Alert variant="danger">{signOutError}</Alert>}
      <Button onClick={leaveAuthorSession}>Sign out to switch accounts</Button>
    </Container></>;
  }
  return <><NavHeader /><Container className="py-4">
    {status === 'checking' ? <div role="status"><Spinner size="sm" /> Checking sign-in…</div> :
      status === 'error' ? <Alert variant="danger">{error} <Button variant="outline-danger" onClick={() => { setStatus('checking'); setAttempt(n => n + 1); }}>Retry</Button></Alert> :
        <InstructorSignIn allowAuthor onSignedIn={value => { setIdentity(value); setStatus('ready'); }} />}
  </Container></>;
}
