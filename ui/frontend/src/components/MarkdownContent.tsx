import React, { useMemo } from 'react';
import { marked } from 'marked';

marked.setOptions({ gfm: true, breaks: false });

interface MarkdownContentProps {
  content: string;
}

export const MarkdownContent: React.FC<MarkdownContentProps> = ({ content }) => {
  const html = useMemo(() => marked.parse(content || ''), [content]);

  return (
    <article
      className="markdown-content"
      dangerouslySetInnerHTML={{ __html: String(html) }}
    />
  );
};
