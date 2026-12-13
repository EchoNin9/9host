/** Display names of the block types (Puck labels, the block picker, error locations). */
const LABELS: Record<string, string> = {
  RichText: "Text",
  CallToAction: "Call to action",
  PostList: "Latest posts",
  EventList: "Upcoming events",
  LinkList: "Links",
  PricingTable: "Pricing table",
  ImageText: "Image and text",
  LogoRow: "Logo row",
  SocialLinks: "Social links",
  ButtonGroup: "Buttons",
  CardGrid: "Cards",
}

export const blockLabel = (type: string) => LABELS[type] ?? type
