import { Disclosure } from './ui/Disclosure';
import { MessageContent } from './MessageContent';
import { planSections } from '../planSections';

export function PlanReader({ markdown }: { markdown: string }) {
  return <>
    {planSections(markdown).map((section, index) => <Disclosure className="plan-section" key={index} title={<>
        <span className="plan-section-title">{section.title}</span>
        <span className="plan-section-preview"><strong>{section.hasTldr ? 'TL;DR' : 'Excerpt'}: </strong>{section.preview}</span>
        <span className="plan-section-toggle"><span className="plan-read-more">Read more</span><span className="plan-read-less">Read less</span></span>
      </>}>
      <MessageContent text={section.markdown} />
    </Disclosure>)}
    <Disclosure className="plan-full" title="Read full plan"><MessageContent text={markdown} /></Disclosure>
  </>;
}
