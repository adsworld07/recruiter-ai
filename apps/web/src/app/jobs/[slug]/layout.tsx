export const metadata = {
  // D51: the job page is the company's page; Recruiter AI is named only in its footer.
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
      backgroundColor: "var(--color-background)",
      fontFamily: "var(--font-sans)",
      color: "var(--color-text-primary)"
    }}>
      {children}
    </div>
  );
}
