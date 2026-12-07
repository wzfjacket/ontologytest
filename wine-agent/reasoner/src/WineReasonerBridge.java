import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.util.*;
import java.util.stream.Collectors;
import com.fasterxml.jackson.databind.JsonNode;
import com.fasterxml.jackson.databind.ObjectMapper;
import com.fasterxml.jackson.databind.node.*;
import org.semanticweb.owlapi.apibinding.OWLManager;
import org.semanticweb.owlapi.model.*;
import org.semanticweb.owlapi.profiles.*;
import org.semanticweb.owlapi.reasoner.*;
import org.semanticweb.owlapi.util.SimpleShortFormProvider;
import org.semanticweb.owlapi.util.BidirectionalShortFormProviderAdapter;
import org.semanticweb.owlapi.expression.ShortFormEntityChecker;
import org.semanticweb.owlapi.util.mansyntax.ManchesterOWLSyntaxParser;
import org.semanticweb.owlapi.manchestersyntax.renderer.ManchesterOWLSyntaxOWLObjectRendererImpl;

/** Local stdin/stdout bridge: OWLAPI 4.5 + HermiT, no network listener. */
public final class WineReasonerBridge {
    private static final ObjectMapper JSON = new ObjectMapper();
    private static final String BASE = "https://example.org/wine-learning#";
    private static final String XSD = "http://www.w3.org/2001/XMLSchema#";
    private final ManchesterOWLSyntaxOWLObjectRendererImpl renderer = new ManchesterOWLSyntaxOWLObjectRendererImpl();
    private OWLOntologyManager manager;
    private OWLOntology ontology;
    private OWLReasoner reasoner;
    private BidirectionalShortFormProviderAdapter shortForms;
    private ObjectNode catalog;
    private String ontologyHash;
    private boolean consistent;

    private static final class BridgeException extends RuntimeException {
        final String code;
        BridgeException(String code, String message) { super(message); this.code = code; }
    }
    private static String required(JsonNode node, String key) {
        JsonNode value = node.get(key);
        if (value == null || !value.isTextual() || value.asText().trim().isEmpty())
            throw new BridgeException("INVALID_REQUEST", "Required non-empty string: " + key);
        return value.asText();
    }
    private static IRI fullIri(String value) {
        if (!value.matches("https?://[^\\s]+|urn:[^\\s]+"))
            throw new BridgeException("INVALID_IRI", "Expected absolute HTTP(S) or URN IRI");
        return IRI.create(value);
    }
    private static String sha256(byte[] bytes) throws Exception {
        byte[] digest = MessageDigest.getInstance("SHA-256").digest(bytes);
        StringBuilder result = new StringBuilder();
        for (byte b : digest) result.append(String.format("%02x", b & 255));
        return result.toString();
    }
    private static <E extends OWLEntity> E findEntity(Set<E> entities, String name, String type) {
        List<E> matches = entities.stream().filter(e -> e.getIRI().toString().equals(name) || e.getIRI().getShortForm().equals(name)).collect(Collectors.toList());
        if (matches.size() != 1) throw new BridgeException("UNKNOWN_VOCABULARY", "Expected one known " + type + ": " + name);
        return matches.get(0);
    }
    private String render(OWLObject obj) { return renderer.render(obj); }
    private ArrayNode strings(Collection<String> values) {
        ArrayNode array = JSON.createArrayNode();
        values.stream().distinct().sorted().forEach(array::add);
        return array;
    }
    private ObjectNode describeEntity(OWLEntity entity, OWLOntology o) {
        ObjectNode item = JSON.createObjectNode();
        String name = entity.getIRI().getShortForm();
        item.put("name", name); item.put("iri", entity.getIRI().toString()); item.put("label", name);
        List<String> comments = new ArrayList<>();
        for (OWLAnnotationAssertionAxiom a : o.getAnnotationAssertionAxioms(entity.getIRI())) {
            if (!(a.getValue() instanceof OWLLiteral)) continue;
            String text = ((OWLLiteral) a.getValue()).getLiteral();
            String property = a.getProperty().getIRI().getShortForm();
            if (property.equals("label")) item.put("label", text);
            if (property.equals("chineseName")) item.put("chinese_name", text);
            if (property.equals("comment")) comments.add(text);
        }
        item.put("comment", String.join("\n", comments));
        return item;
    }
    private ObjectNode describeOntology(OWLOntology o) {
        ObjectNode result = JSON.createObjectNode();
        ArrayNode classes = result.putArray("classes");
        o.getClassesInSignature().stream().filter(c -> !c.isOWLThing() && !c.isOWLNothing()).sorted(Comparator.comparing(c -> c.getIRI().toString())).forEach(c -> {
            ObjectNode item = describeEntity(c, o);
            List<String> definitions = new ArrayList<>();
            for (OWLEquivalentClassesAxiom ax : o.getEquivalentClassesAxioms(c))
                for (OWLClassExpression ex : ax.getClassExpressionsMinus(c)) definitions.add(render(ex));
            item.set("definitions", strings(definitions));
            item.put("definition", String.join(" ; ", definitions));
            List<String> parents = new ArrayList<>();
            for (OWLSubClassOfAxiom ax : o.getSubClassAxiomsForSubClass(c)) parents.add(render(ax.getSuperClass()));
            item.set("superclasses", strings(parents)); classes.add(item);
        });
        ArrayNode objects = result.putArray("object_properties");
        o.getObjectPropertiesInSignature().stream().sorted(Comparator.comparing(p -> p.getIRI().toString())).forEach(p -> {
            ObjectNode item = describeEntity(p, o);
            List<String> domains = new ArrayList<>(), ranges = new ArrayList<>(), inverse = new ArrayList<>(), chains = new ArrayList<>();
            o.getObjectPropertyDomainAxioms(p).forEach(a -> domains.add(render(a.getDomain())));
            o.getObjectPropertyRangeAxioms(p).forEach(a -> ranges.add(render(a.getRange())));
            for (OWLInverseObjectPropertiesAxiom a : o.getInverseObjectPropertyAxioms(p)) inverse.add(render(a.getFirstProperty().equals(p) ? a.getSecondProperty() : a.getFirstProperty()));
            for (OWLSubPropertyChainOfAxiom a : o.getAxioms(AxiomType.SUB_PROPERTY_CHAIN_OF)) if (a.getSuperProperty().equals(p))
                chains.add(a.getPropertyChain().stream().map(this::render).collect(Collectors.joining(" o ")) + " -> " + render(p));
            item.set("domains", strings(domains)); item.set("ranges", strings(ranges)); item.set("inverses", strings(inverse)); item.set("chains", strings(chains));
            item.put("functional", !o.getFunctionalObjectPropertyAxioms(p).isEmpty()); item.put("transitive", !o.getTransitiveObjectPropertyAxioms(p).isEmpty());
            item.put("definition", String.join(" ; ", chains)); objects.add(item);
        });
        ArrayNode data = result.putArray("data_properties");
        o.getDataPropertiesInSignature().stream().sorted(Comparator.comparing(p -> p.getIRI().toString())).forEach(p -> {
            ObjectNode item = describeEntity(p, o);
            List<String> domains = new ArrayList<>(), ranges = new ArrayList<>();
            o.getDataPropertyDomainAxioms(p).forEach(a -> domains.add(render(a.getDomain())));
            o.getDataPropertyRangeAxioms(p).forEach(a -> ranges.add(render(a.getRange())));
            item.set("domains", strings(domains)); item.set("ranges", strings(ranges));
            item.put("functional", !o.getFunctionalDataPropertyAxioms(p).isEmpty()); item.put("definition", ""); data.add(item);
        });
        result.put("ontology_iri", o.getOntologyID().getOntologyIRI().isPresent() ? o.getOntologyID().getOntologyIRI().get().toString() : "");
        return result;
    }
    private ObjectNode load(JsonNode request) throws Exception {
        long started = System.nanoTime();
        Path path = Paths.get(required(request, "ontology_path"));
        if (!Files.isRegularFile(path) || Files.size(path) > 10 * 1024 * 1024) throw new BridgeException("INVALID_ONTOLOGY", "OWL file missing or exceeds 10 MB");
        byte[] owlBytes = Files.readAllBytes(path);
        // Do not permit DTD/entity expansion or remote OWL imports in this offline service.
        String owlText = new String(owlBytes, StandardCharsets.UTF_8);
        if (owlText.toUpperCase(Locale.ROOT).contains("<!DOCTYPE") || owlText.toUpperCase(Locale.ROOT).contains("<!ENTITY"))
            throw new BridgeException("UNSUPPORTED_ONTOLOGY", "DTD and XML entities are not allowed");
        OWLOntologyManager nextManager = OWLManager.createOWLOntologyManager();
        nextManager.getIRIMappers().add(iri -> IRI.create("file:///__wine_agent_external_imports_disabled__/not_available.owl"));
        OWLOntology next = nextManager.loadOntologyFromOntologyDocument(new ByteArrayInputStream(owlBytes));
        if (!next.getImportsDeclarations().isEmpty()) throw new BridgeException("UNSUPPORTED_ONTOLOGY", "External imports are not allowed; merge required ontologies locally first");
        // Preserve schema, restrictions, enumerations, DifferentIndividuals and annotations, replace mutable ABox facts.
        Set<OWLAxiom> assertions = new HashSet<>();
        assertions.addAll(next.getAxioms(AxiomType.CLASS_ASSERTION));
        assertions.addAll(next.getAxioms(AxiomType.OBJECT_PROPERTY_ASSERTION));
        assertions.addAll(next.getAxioms(AxiomType.DATA_PROPERTY_ASSERTION));
        assertions.addAll(next.getAxioms(AxiomType.NEGATIVE_OBJECT_PROPERTY_ASSERTION));
        assertions.addAll(next.getAxioms(AxiomType.NEGATIVE_DATA_PROPERTY_ASSERTION));
        nextManager.removeAxioms(next, assertions);
        JsonNode facts = request.get("facts");
        if (facts == null || !facts.isArray() || facts.size() > 100000) throw new BridgeException("INVALID_REQUEST", "facts must be an array of at most 100000 items");
        OWLDataFactory df = nextManager.getOWLDataFactory();
        Set<OWLClass> knownClasses = new HashSet<>(next.getClassesInSignature());
        Set<OWLObjectProperty> knownObjects = new HashSet<>(next.getObjectPropertiesInSignature());
        Set<OWLDataProperty> knownData = new HashSet<>(next.getDataPropertiesInSignature());
        Set<OWLAxiom> newFacts = new HashSet<>();
        for (JsonNode fact : facts) {
            OWLNamedIndividual subject = df.getOWLNamedIndividual(fullIri(required(fact, "subject")));
            String kind = required(fact, "kind");
            if (kind.equals("type")) newFacts.add(df.getOWLClassAssertionAxiom(findEntity(knownClasses, required(fact, "class"), "class"), subject));
            else if (kind.equals("object")) newFacts.add(df.getOWLObjectPropertyAssertionAxiom(findEntity(knownObjects, required(fact, "property"), "object property"), subject, df.getOWLNamedIndividual(fullIri(required(fact, "object")))));
            else if (kind.equals("data")) {
                String datatype = required(fact, "datatype");
                if (!Arrays.asList("string", "integer", "decimal").contains(datatype)) throw new BridgeException("INVALID_DATATYPE", "Allowed datatypes: string, integer, decimal");
                JsonNode value = fact.get("value");
                if (value == null || value.isNull() || value.isContainerNode()) throw new BridgeException("INVALID_REQUEST", "Data value must be a non-null scalar");
                String lexical = value.asText();
                if (datatype.equals("integer")) new java.math.BigInteger(lexical);
                if (datatype.equals("decimal")) { new java.math.BigDecimal(lexical); if (lexical.contains("e") || lexical.contains("E")) throw new BridgeException("INVALID_DATATYPE", "xsd:decimal cannot contain exponent"); }
                newFacts.add(df.getOWLDataPropertyAssertionAxiom(findEntity(knownData, required(fact, "property"), "data property"), subject, df.getOWLLiteral(lexical, df.getOWLDatatype(IRI.create(XSD + datatype)))));
            } else throw new BridgeException("INVALID_REQUEST", "Unknown fact kind: " + kind);
        }
        nextManager.addAxioms(next, newFacts);
        OWLProfileReport profile = new OWL2DLProfile().checkOntology(next);
        if (!profile.isInProfile()) throw new BridgeException("OWL_PROFILE_ERROR", profile.toString());
        OWLReasoner nextReasoner = new org.semanticweb.HermiT.ReasonerFactory().createReasoner(next, new SimpleConfiguration(60000));
        boolean nextConsistent;
        try { nextConsistent = nextReasoner.isConsistent(); }
        catch (Exception ex) { nextReasoner.dispose(); throw ex; }
        if (reasoner != null) reasoner.dispose();
        if (shortForms != null) shortForms.dispose();
        manager = nextManager; ontology = next; reasoner = nextReasoner; consistent = nextConsistent;
        shortForms = new BidirectionalShortFormProviderAdapter(manager, ontology.getImportsClosure(), new SimpleShortFormProvider());
        ontologyHash = sha256(owlBytes); catalog = describeOntology(ontology);
        ObjectNode result = catalog.deepCopy();
        result.set("catalog", catalog.deepCopy());
        result.put("consistent", consistent); result.put("ontology_hash", ontologyHash); result.put("profile", "OWL 2 DL");
        result.put("instance_count", ontology.getIndividualsInSignature().size()); result.put("fact_count", newFacts.size());
        result.put("elapsed_ms", (System.nanoTime() - started) / 1000000);
        return result;
    }
    private void requireLoaded() {
        if (ontology == null) throw new BridgeException("NOT_LOADED", "Call load first");
        if (!consistent) throw new BridgeException("INCONSISTENT_ONTOLOGY", "Loaded ontology is inconsistent; fix source facts before querying");
    }
    private ObjectNode query(JsonNode request) {
        requireLoaded(); long started = System.nanoTime();
        String expression = required(request, "expression");
        if (expression.length() > 4000) throw new BridgeException("INVALID_EXPRESSION", "Expression exceeds 4000 characters");
        ManchesterOWLSyntaxParser parser = OWLManager.createManchesterParser();
        parser.setDefaultOntology(ontology); parser.setOWLEntityChecker(new ShortFormEntityChecker(shortForms)); parser.setStringToParse(expression);
        OWLClassExpression parsed = parser.parseClassExpression();
        ObjectNode result = JSON.createObjectNode(); result.put("expression", expression); result.put("normalized_expression", render(parsed));
        Set<OWLNamedIndividual> matches = entailedInstances(parsed);
        result.set("instances", strings(matches.stream().map(i -> i.getIRI().toString()).collect(Collectors.toList())));
        result.put("count", matches.size()); result.put("ontology_hash", ontologyHash); result.put("elapsed_ms", (System.nanoTime() - started) / 1000000);
        return result;
    }
    private Set<OWLNamedIndividual> entailedInstances(OWLClassExpression expression) {
        // These identities are exact entailment transformations, not database shortcuts.
        // They avoid repeated whole-ABox consistency tests for common nominal lookups.
        if (expression instanceof OWLObjectIntersectionOf) {
            Set<OWLNamedIndividual> intersection = null;
            for (OWLClassExpression operand : ((OWLObjectIntersectionOf) expression).getOperands()) {
                Set<OWLNamedIndividual> part = entailedInstances(operand);
                if (intersection == null) intersection = new HashSet<>(part); else intersection.retainAll(part);
                if (intersection.isEmpty()) return intersection;
            }
            return intersection == null ? Collections.emptySet() : intersection;
        }
        if (expression instanceof OWLObjectHasValue) {
            OWLObjectHasValue hasValue = (OWLObjectHasValue) expression;
            if (hasValue.getFiller().isNamed())
                return reasoner.getObjectPropertyValues(hasValue.getFiller().asOWLNamedIndividual(), hasValue.getProperty().getInverseProperty()).getFlattened();
        }
        return reasoner.getInstances(expression, false).getFlattened();
    }
    private ObjectNode inspect(JsonNode request) {
        requireLoaded(); String subjectText = required(request, "subject");
        OWLNamedIndividual subject = manager.getOWLDataFactory().getOWLNamedIndividual(fullIri(subjectText));
        if (!ontology.containsIndividualInSignature(subject.getIRI())) throw new BridgeException("UNKNOWN_INDIVIDUAL", "Individual is not present in the loaded snapshot");
        ObjectNode result = JSON.createObjectNode(); result.put("subject", subjectText); result.put("ontology_hash", ontologyHash);
        result.set("inferred_types", strings(reasoner.getTypes(subject, false).getFlattened().stream().filter(c -> !c.isOWLThing()).map(c -> c.getIRI().getShortForm()).collect(Collectors.toList())));
        result.set("asserted_types", strings(ontology.getClassAssertionAxioms(subject).stream().map(a -> render(a.getClassExpression())).collect(Collectors.toList())));
        ArrayNode facts = result.putArray("asserted_facts");
        for (OWLObjectPropertyAssertionAxiom a : ontology.getObjectPropertyAssertionAxioms(subject)) {
            ObjectNode item = facts.addObject(); item.put("kind", "object"); item.put("property", render(a.getProperty())); item.put("object", a.getObject().asOWLNamedIndividual().getIRI().toString());
        }
        for (OWLDataPropertyAssertionAxiom a : ontology.getDataPropertyAssertionAxioms(subject)) {
            ObjectNode item = facts.addObject(); item.put("kind", "data"); item.put("property", render(a.getProperty())); item.put("value", a.getObject().getLiteral()); item.put("datatype", a.getObject().getDatatype().getIRI().toString());
        }
        ObjectNode relations = result.putObject("inferred_object_values");
        for (OWLObjectProperty p : ontology.getObjectPropertiesInSignature()) {
            List<String> values = reasoner.getObjectPropertyValues(subject, p).getFlattened().stream().map(i -> i.getIRI().toString()).collect(Collectors.toList());
            if (!values.isEmpty()) relations.set(p.getIRI().getShortForm(), strings(values));
        }
        return result;
    }
    private ObjectNode dispatch(JsonNode request) throws Exception {
        String action = required(request, "action");
        if (action.equals("load")) return load(request);
        if (action.equals("query")) return query(request);
        if (action.equals("inspect")) return inspect(request);
        if (action.equals("describe")) { requireLoaded(); ObjectNode result = catalog.deepCopy(); result.put("ontology_hash", ontologyHash); result.put("consistent", consistent); return result; }
        if (action.equals("ping")) { ObjectNode result = JSON.createObjectNode(); result.put("service", "WineReasonerBridge"); result.put("engine", "OWLAPI 4.5.29 + HermiT 1.4.3.456"); result.put("loaded", ontology != null); return result; }
        throw new BridgeException("UNKNOWN_ACTION", "Unknown action: " + action);
    }
    public static void main(String[] args) throws Exception {
        // Libraries are not allowed to contaminate stdout, which belongs exclusively to the protocol.
        PrintStream protocolOut = new PrintStream(new FileOutputStream(FileDescriptor.out), true, "UTF-8");
        System.setOut(new PrintStream(new FileOutputStream(FileDescriptor.err), true, "UTF-8"));
        WineReasonerBridge bridge = new WineReasonerBridge();
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(System.in, StandardCharsets.UTF_8))) {
            String line;
            while ((line = reader.readLine()) != null) {
                if (line.trim().isEmpty()) continue;
                ObjectNode response = JSON.createObjectNode(); response.putNull("id");
                try {
                    if (line.length() > 40 * 1024 * 1024) throw new BridgeException("INVALID_REQUEST", "Request exceeds 40 MB");
                    JsonNode request = JSON.readTree(line);
                    if (request == null || !request.isObject()) throw new BridgeException("INVALID_REQUEST", "Request must be a JSON object");
                    if (request.has("id")) response.set("id", request.get("id"));
                    ObjectNode result = bridge.dispatch(request); response.put("ok", true); response.set("result", result);
                } catch (Exception ex) {
                    response.put("ok", false); ObjectNode error = response.putObject("error");
                    error.put("code", ex instanceof BridgeException ? ((BridgeException) ex).code : ex.getClass().getSimpleName());
                    String message = ex.getMessage(); error.put("message", message == null ? ex.getClass().getSimpleName() : message.substring(0, Math.min(3000, message.length())));
                    System.err.println("WineReasonerBridge: " + error.get("code").asText());
                }
                protocolOut.println(JSON.writeValueAsString(response));
            }
        } finally { if (bridge.reasoner != null) bridge.reasoner.dispose(); if (bridge.shortForms != null) bridge.shortForms.dispose(); }
    }
}
