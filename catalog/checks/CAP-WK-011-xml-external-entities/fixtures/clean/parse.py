from lxml import etree


def parse(payload):
    parser = etree.XMLParser(resolve_entities=False, load_dtd=False)
    return etree.fromstring(payload, parser=parser)
