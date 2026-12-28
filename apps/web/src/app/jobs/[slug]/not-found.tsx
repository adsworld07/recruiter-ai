export default function JobNotFound() {
  return (
    <div className="auth-page error-page" role="main">
      <div className="auth-card">
        <h1>This job isn&apos;t available</h1>
        <p className="subtitle">
          It may have been filled or closed. If someone shared this link with you, ask them for a new one.
        </p>
      </div>
    </div>
  );
}
