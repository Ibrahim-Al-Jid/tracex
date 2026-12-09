from lxml import etree


def parse(payload):
    parser = etree.XMLParser(resolve_entities=True)
    return etree.fromstring(payload, parser=parser)
