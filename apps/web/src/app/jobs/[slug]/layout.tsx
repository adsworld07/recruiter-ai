export const metadata = {
  // The job page is the company's page; Recruiter AI is named only in its footer.
  title: { absolute: "Apply" },
  description: "Apply for this role.",
};

export default function PublicJobLayout({
  children,
}: {
  children: React.ReactNode;
}) {
  return (
    <div style={{ 
      minHeight: "100vh", 
      backgroundColor: "var(--ground)",
      fontFamily: "var(--face)",
      color: "var(--text)"
    }}>
      {children}
    </div>
  );
}
